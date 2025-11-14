# services/round_service.py - Optimized Round Processing
import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

import redis.asyncio as redis
from kafka import KafkaProducer
from sqlalchemy import select, update, func, and_
from sqlalchemy.ext.asyncio import AsyncSession, AsyncEngine
from sqlalchemy.orm import selectinload

from ..core.config import settings
from ..models.database import (
    Member,
    Round,
    RoundParticipant,
    PrizeUnlock,
    EscrowRecord,
    PaymentTransaction,
    AuditLog,
)
from ..models.requests import ParticipationRequest
from ..core.security import generate_audit_hash

logger = logging.getLogger(__name__)


class RoundService:
    """High-performance round processing service"""

    def __init__(self, engine: AsyncEngine, redis_client: redis.Redis):
        self.engine = engine
        self.redis = redis_client
        self.kafka_producer: Optional[KafkaProducer] = None
        self.round_queue: asyncio.Queue = asyncio.Queue(maxsize=10000)
        self.processing_semaphore: asyncio.Semaphore = asyncio.Semaphore(
            settings.max_concurrent_rounds
        )

    async def start_round_processor(self):
        """Start background round processing"""
        # Initialize Kafka producer
        self.kafka_producer = KafkaProducer(
            bootstrap_servers=settings.kafka_brokers,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            compression_type="gzip",
            batch_size=16384,
            linger_ms=10,
        )

        # Start worker tasks
        workers = [
            asyncio.create_task(self._round_processor_worker(i)) for i in range(10)
        ]  # 10 concurrent workers

        # Start round scheduler
        scheduler_task = asyncio.create_task(self._round_scheduler())

        logger.info("Round processor started with 10 workers")

        # Keep running
        await asyncio.gather(*workers, scheduler_task)

    async def _round_scheduler(self):
        """Schedule rounds at high frequency"""
        last_round_time = datetime.utcnow()
        round_counter = 1

        while True:
            try:
                current_time = datetime.utcnow()

                # Calculate optimal round frequency based on system load
                system_load = await self._get_system_load()
                if system_load < 0.7:
                    interval_seconds = 0.1  # 10 rounds per second
                elif system_load < 0.9:
                    interval_seconds = 0.2  # 5 rounds per second
                else:
                    interval_seconds = 0.5  # 2 rounds per second

                # Check if it's time for next round
                if (current_time - last_round_time).total_seconds() >= interval_seconds:
                    # Create new round data
                    round_data = {
                        "round_number": round_counter,
                        "start_time": current_time.isoformat(),
                        "contribution_amount": settings.default_contribution_amount,
                    }

                    # Add to processing queue
                    try:
                        await asyncio.wait_for(self.round_queue.put(round_data), timeout=0.1)
                        round_counter += 1
                        last_round_time = current_time
                    except asyncio.TimeoutError:
                        logger.warning("Round queue is full, skipping round")

                # Small sleep to prevent busy waiting
                await asyncio.sleep(0.01)

            except Exception as e:
                logger.error(f"Round scheduler error: {e}")
                await asyncio.sleep(1)

    async def _round_processor_worker(self, worker_id: int):
        """Process rounds from the queue"""
        logger.info(f"Round processor worker {worker_id} started")
        while True:
            try:
                round_data = await self.round_queue.get()
                async with self.processing_semaphore:
                    await self._process_round(round_data)
                self.round_queue.task_done()
            except Exception as e:
                logger.error(f"Worker {worker_id} round processing error: {e}")
                await asyncio.sleep(0.1)

    async def _process_round(self, round_data: Dict):
        """Process a single round with optimal performance"""
        start_time = time.time()
        try:
            async with self.engine.begin() as conn:
                session = AsyncSession(conn)

                # Create round record
                new_round = Round(
                    round_number=round_data["round_number"],
                    contribution_amount=round_data["contribution_amount"],
                    start_time=datetime.fromisoformat(round_data["start_time"]),
                    status="active",
                )
                session.add(new_round)
                await session.flush()  # Get round_id

                # Get eligible participants
                participants = await self._get_eligible_participants(session)
                if not participants:
                    new_round.status = "cancelled"
                    await session.commit()
                    return

                # Calculate pool and distributions
                total_pool = len(participants) * Decimal(str(round_data["contribution_amount"]))
                foreman_commission = total_pool * Decimal(str(settings.foreman_commission))
                available_pool = total_pool - foreman_commission

                # Select winner
                winner = await self._select_winner_optimized(participants, new_round.round_id, session)

                # Calculate prize distribution
                base_prize = available_pool * Decimal("0.75")
                dividend_pool = available_pool * Decimal("0.25")

                # Winner prize unlock
                unlock_data = await self._calculate_prize_unlock(winner, base_prize, participants, session)

                # Update round
                new_round.winner_id = winner.member_id
                new_round.participant_count = len(participants)
                new_round.total_pool = total_pool
                new_round.winner_payout = unlock_data["immediate_payout"]
                new_round.escrow_held = unlock_data["escrow_held"]
                new_round.dividend_pool = dividend_pool
                new_round.foreman_commission = foreman_commission
                new_round.status = "completed"
                new_round.end_time = datetime.utcnow()
                new_round.audit_hash = generate_audit_hash(new_round)

                # Bulk create participant records
                participant_records = []
                dividend_per_member = dividend_pool / max(len(participants) - 1, 1)
                for participant in participants:
                    is_winner = participant.member_id == winner.member_id
                    participant_records.append(
                        RoundParticipant(
                            round_id=new_round.round_id,
                            member_id=participant.member_id,
                            contributed=True,
                            contribution_amount=round_data["contribution_amount"],
                            payment_status="completed",
                            is_winner=is_winner,
                            dividend_amount=unlock_data["immediate_payout"] if is_winner else dividend_per_member,
                            joined_at=datetime.utcnow(),
                            verified_at=datetime.utcnow(),
                        )
                    )
                session.add_all(participant_records)

                # Create escrow record if needed
                if unlock_data["escrow_held"] > 0:
                    escrow_record = EscrowRecord(
                        member_id=winner.member_id,
                        source_round_id=new_round.round_id,
                        escrow_amount=unlock_data["escrow_held"],
                        release_round=new_round.round_id + settings.escrow_release_rounds,
                        status="locked",
                    )
                    session.add(escrow_record)

                # Bulk update member stats
                await self._bulk_update_member_stats(
                    participants,
                    winner,
                    round_data["contribution_amount"],
                    unlock_data["immediate_payout"],
                    dividend_per_member,
                    session,
                )

                await session.commit()

                # Publish round completion event
                self._publish_round_event(
                    "round_completed",
                    {
                        "round_id": new_round.round_id,
                        "round_number": new_round.round_number,
                        "winner_id": winner.member_id,
                        "participants": len(participants),
                        "processing_time_ms": int((time.time() - start_time) * 1000),
                    },
                )

                logger.info(
                    f"Round {new_round.round_number} completed in {(time.time() - start_time) * 1000:.2f}ms "
                    f"with {len(participants)} participants"
                )

        except Exception as e:
            logger.error(f"Round processing error: {e}")
            self._publish_round_event(
                "round_error",
                {"round_number": round_data.get("round_number"), "error": str(e)},
            )

    async def _get_eligible_participants(self, session: AsyncSession) -> List[Member]:
        """Get eligible participants with caching"""
        cache_key = "eligible_participants"
        cached = await self.redis.get(cache_key)
        if cached:
            participant_ids = json.loads(cached)
            stmt = (
                select(Member)
                .where(
                    and_(
                        Member.member_id.in_(participant_ids),
                        Member.active_status.is_(True),
                        Member.kyc_verified.is_(True),
                    )
                )
                .options(selectinload(Member.participations))
            )
            result = await session.execute(stmt)
            participants = result.scalars().all()
            if participants:
                return participants

        # Cache miss or empty
        stmt = (
            select(Member)
            .where(
                and_(
                    Member.active_status.is_(True),
                    Member.kyc_verified.is_(True),
                    Member.total_participations >= 0,
                )
            )
            .options(selectinload(Member.participations))
            .limit(10000)
        )
        result = await session.execute(stmt)
        participants = result.scalars().all()

        if participants:
            participant_ids = [p.member_id for p in participants]
            await self.redis.setex(cache_key, 60, json.dumps(participant_ids))
        return participants
    

    async def _select_winner_optimized(
        self, participants: List[Member], round_id: int, session: AsyncSession
    ) -> Member:
        """Optimized winner selection with cached weights."""
        # Calculate weights for all participants
        weights = {}
        total_weight = 0
        for participant in participants:
            weight = await self._calculate_member_weight(participant, participants)
            weights[participant.member_id] = weight
            total_weight += weight

        if total_weight <= 0:
            # Fallback if all weights are zero
            return participants[0]

        # Deterministic selection using round_id as seed
        seed_data = f"{settings.secret_key}{round_id}{''.join(sorted(str(p.member_id) for p in participants))}"
        hash_hex = hashlib.sha256(seed_data.encode()).hexdigest()
        hash_int = int(hash_hex[:16], 16)

        # Weighted selection
        threshold = (hash_int % int(total_weight * 1000)) / 1000.0
        cumulative_weight = 0

        # Sort participants by weight descending for deterministic order
        sorted_participants = sorted(participants, key=lambda p: weights[p.member_id], reverse=True)

        for participant in sorted_participants:
            cumulative_weight += weights[participant.member_id]
            if cumulative_weight >= threshold:
                return participant

        # Fallback
        return sorted_participants[0]


    async def _calculate_member_weight(
        self, member: Member, all_participants: List[Member]
    ) -> float:
        """Calculate member weight with caching."""
        cache_key = f"member_weight:{member.member_id}"
        cached_weight = await self.redis.get(cache_key)
        if cached_weight:
            return float(cached_weight)

        # Contribution weight
        total_contributions = [p.total_contributed for p in all_participants]
        avg_contribution = sum(total_contributions) / len(total_contributions) if total_contributions else 1
        contribution_weight = float(member.total_contributed) / float(avg_contribution)

        # Fairness weight
        total_fails = [p.total_fails for p in all_participants]
        total_wins = [p.total_wins for p in all_participants]

        avg_fails = sum(total_fails) / len(total_fails) if total_fails else 0
        avg_wins = sum(total_wins) / len(total_wins) if total_wins else 0

        max_fails = max(total_fails) if total_fails else 1
        min_fails = min(total_fails) if total_fails else 0
        max_wins = max(total_wins) if total_wins else 1
        min_wins = min(total_wins) if total_wins else 0

        fails_component = 0.6 * ((member.total_fails - avg_fails) / (max_fails - min_fails + 1e-6))
        wins_component = 0.4 * ((member.total_wins - avg_wins) / (max_wins - min_wins + 1e-6))
        fairness_weight = max(0.5, 1.0 + fails_component + wins_component)  # minimum 0.5

        # Final weight with persistence factor
        final_weight = contribution_weight * fairness_weight * float(member.persistence_multiplier or 1.0)

        # Cache for 5 minutes
        await self.redis.setex(cache_key, 300, str(final_weight))
        return final_weight

    async def _calculate_prize_unlock(
        self,
        winner: Member,
        base_prize: Decimal,
        all_participants: List[Member],
        session: AsyncSession
    ) -> Dict:
        """Calculate prize unlock with persistence bonus"""
        # Base unlock percentage
        base_unlock_pct = settings.base_unlock_percentage

        # Get persistence tier multiplier
        tier_multiplier = float(winner.persistence_multiplier)

        # Calculate member weight (cached from selection)
        cache_key = f"member_weight:{winner.member_id}"
        cached_weight = await self.redis.get(cache_key)
        member_weight = float(cached_weight) if cached_weight else 1.0

        # Enhanced unlock calculation
        unlock_percentage = min(1.0, member_weight * base_unlock_pct * tier_multiplier)

        # Calculate payouts
        immediate_payout = base_prize * Decimal(str(unlock_percentage))
        escrow_held = base_prize - immediate_payout

        return {
            'immediate_payout': immediate_payout,
            'escrow_held': escrow_held,
            'unlock_percentage': unlock_percentage,
            'tier_multiplier': tier_multiplier,
            'member_weight': member_weight
        }


    async def _bulk_update_member_stats(
        self,
        participants: List[Member],
        winner: Member,
        contribution_amount: float,
        winner_payout: Decimal,
        dividend_amount: Decimal,
        session: AsyncSession
    ):
        """Bulk update member statistics for performance"""
        updates = []

        for participant in participants:
            is_winner = participant.member_id == winner.member_id

            # Calculate new stats
            new_participations = participant.total_participations + 1
            new_wins = participant.total_wins + (1 if is_winner else 0)
            new_fails = participant.total_fails + (0 if is_winner else 1)
            new_contributed = participant.total_contributed + Decimal(str(contribution_amount))
            new_received = participant.total_received + (winner_payout if is_winner else Decimal(str(dividend_amount)))

            # Update persistence tier if needed
            new_tier, new_multiplier = self._calculate_persistence_tier(new_participations)

            updates.append({
                'member_id': participant.member_id,
                'total_participations': new_participations,
                'total_wins': new_wins,
                'total_fails': new_fails,
                'total_contributed': new_contributed,
                'total_received': new_received,
                'persistence_tier': new_tier,
                'persistence_multiplier': new_multiplier,
                'last_activity': datetime.utcnow(),
                'updated_at': datetime.utcnow()
            })

        # Execute individual updates (can be optimized with bulk operations)
        for update_data in updates:
            stmt = (
                update(Member)
                .where(Member.member_id == update_data['member_id'])
                .values({k: v for k, v in update_data.items() if k != 'member_id'})
            )
            await session.execute(stmt)

            # Clear cached weight
            await self.redis.delete(f"member_weight:{update_data['member_id']}")


    def _calculate_persistence_tier(self, participations: int) -> Tuple[str, Decimal]:
        """Calculate persistence tier and multiplier"""
        if participations < 1000:
            return 'Bronze', Decimal('1.0')
        elif participations < 5000:
            return 'Silver', Decimal('1.1')
        elif participations < 10000:
            return 'Gold', Decimal('1.2')
        elif participations < 20000:
            return 'Platinum', Decimal('1.3')
        else:
            return 'Diamond', Decimal('1.5')


    def _publish_round_event(self, event_type: str, data: Dict):
        """Publish round event to Kafka"""
        try:
            event = {
                'event_type': event_type,
                'timestamp': datetime.utcnow().isoformat(),
                'data': data
            }
            self.kafka_producer.send('round_events', value=event)
        except Exception as e:
            logger.error(f"Failed to publish round event: {e}")


    async def _get_system_load(self) -> float:
        """Get current system load metric"""
        try:
            # Simple load calculation based on queue size
            queue_size = self.round_queue.qsize()
            max_queue_size = 10000
            return min(1.0, queue_size / max_queue_size)
        except:
            return 0.5  # Default moderate load


    # Public API methods
    async def participate_in_round(
        self,
        member_id: str,
        request: ParticipationRequest,
        session: AsyncSession
    ) -> Dict:
        """Handle round participation request"""
        # Verify member eligibility
        stmt = select(Member).where(Member.member_id == member_id)
        result = await session.execute(stmt)
        member = result.scalar_one_or_none()

        if not member or not member.active_status or not member.kyc_verified:
            raise ValueError("Member not eligible for participation")

        # Add member to eligible participants cache
        cache_key = "eligible_participants"
        cached_participants = await self.redis.get(cache_key)

        if cached_participants:
            participant_ids = json.loads(cached_participants)
        else:
            participant_ids = []

        if member_id not in participant_ids:
            participant_ids.append(member_id)
            await self.redis.setex(cache_key, 60, json.dumps(participant_ids))

        return {
            'status': 'accepted',
            'member_id': member_id,
            'next_round_estimated': (datetime.utcnow() + timedelta(seconds=0.2)).isoformat()
        }


    async def get_round_status(
        self,
        round_id: int,
        session: AsyncSession
    ) -> Dict:
        """Get round status and results"""
        stmt = (
            select(Round)
            .options(selectinload(Round.participants))
            .where(Round.round_id == round_id)
        )
        result = await session.execute(stmt)
        round_obj = result.scalar_one_or_none()

        if not round_obj:
            raise ValueError("Round not found")

        return {
            'round_id': round_obj.round_id,
            'round_number': round_obj.round_number,
            'status': round_obj.status,
            'participant_count': round_obj.participant_count,
            'winner_id': round_obj.winner_id,
            'total_pool': float(round_obj.total_pool) if round_obj.total_pool else None,
            'start_time': round_obj.start_time.isoformat() if round_obj.start_time else None,
            'end_time': round_obj.end_time.isoformat() if round_obj.end_time else None,
            'processing_time_ms': round_obj.processing_time_ms
        }
