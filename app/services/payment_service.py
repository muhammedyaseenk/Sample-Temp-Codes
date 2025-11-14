import asyncio
import hashlib
import hmac
import json
import logging
from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Optional
import httpx
import redis.asyncio as redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, AsyncEngine
from ..core.config import settings
from ..models.database import PaymentTransaction, Member
from ..models.requests import PaymentWebhookRequest
from core.security import SecurityManager

logger = logging.getLogger(__name__)


class PaymentService:
    """Multi-gateway payment processing service"""
    # 6. Payment Integration

    def __init__(self, engine: AsyncEngine, redis_client: redis.Redis):
        self.engine = engine
        self.redis = redis_client
        self.security = SecurityManager(redis_client)
        self.client = httpx.AsyncClient(timeout=30.0)
        # Payment gateway configurations
        self.gateways = {
            'razorpay': {
                'base_url': 'https://api.razorpay.com/v1',
                'key': settings.payment_gateway_key,
                'secret': settings.payment_gateway_secret
            },
            'phonepe': {
                'base_url': 'https://api.phonepe.com/apis/hermes/pg/v1',
                'key': settings.payment_gateway_key,
                'secret': settings.payment_gateway_secret
            },
            'paytm': {
                'base_url': 'https://securegw.paytm.in/theia/api/v1',
                'key': settings.payment_gateway_key,
                'secret': settings.payment_gateway_secret
            }
        }

    async def start_payment_processor(self):
        """Start background payment processing"""
        # Start webhook processor
        webhook_task = asyncio.create_task(self._webhook_processor())
        # Start payment status updater
        status_task = asyncio.create_task(self._payment_status_updater())
        # Start auto-settlement
        settlement_task = asyncio.create_task(self._auto_settlement_processor())

        logger.info("Payment processor started")
        await asyncio.gather(webhook_task, status_task, settlement_task)

    async def initiate_payment(self, member_id: str, amount: Decimal, purpose: str, gateway: str = 'razorpay') -> Dict:
        """Initiate payment with selected gateway"""
        transaction_id = self.security.generate_secure_id("TXN_")
        try:
            async with self.engine.begin() as conn:
                session = AsyncSession(conn)
                # Create transaction record
                transaction = PaymentTransaction(
                    transaction_id=transaction_id,
                    member_id=member_id,
                    amount=amount,
                    transaction_type=purpose,
                    payment_method='upi',
                    status='pending'
                )
                session.add(transaction)
                await session.commit()

            # Call gateway API
            if gateway == 'razorpay':
                result = await self._initiate_razorpay_payment(transaction_id, amount, member_id)
            elif gateway == 'phonepe':
                result = await self._initiate_phonepe_payment(transaction_id, amount, member_id)
            else:
                raise ValueError(f"Unsupported gateway: {gateway}")

            # Update transaction with gateway response
            async with self.engine.begin() as conn:
                session = AsyncSession(conn)
                stmt = (
                    update(PaymentTransaction)
                    .where(PaymentTransaction.transaction_id == transaction_id)
                    .values(
                        gateway_transaction_id=result.get('gateway_txn_id'),
                        gateway_response=result,
                        status='initiated'
                    )
                )
                await session.execute(stmt)
                await session.commit()

            return {
                'transaction_id': transaction_id,
                'payment_url': result.get('payment_url'),
                'gateway_response': result
            }

        except Exception as e:
            logger.error(f"Payment initiation error: {e}")
            # Update transaction status
            async with self.engine.begin() as conn:
                session = AsyncSession(conn)
                stmt = (
                    update(PaymentTransaction)
                    .where(PaymentTransaction.transaction_id == transaction_id)
                    .values(status='failed', gateway_response={'error': str(e)})
                )
                await session.execute(stmt)
                await session.commit()
            raise ValueError(f"Payment initiation failed: {e}")

    async def _initiate_razorpay_payment(self, transaction_id: str, amount: Decimal, member_id: str) -> Dict:
        """Initiate Razorpay payment"""
        gateway_config = self.gateways['razorpay']
        payload = {
            'amount': int(amount * 100),  # Convert to paise
            'currency': 'INR',
            'receipt': transaction_id,
            'payment_capture': 1,
            'notes': {
                'member_id': member_id,
                'purpose': 'round_participation'
            }
        }
        auth = httpx.BasicAuth(gateway_config['key'], gateway_config['secret'])
        response = await self.client.post(f"{gateway_config['base_url']}/orders", json=payload, auth=auth)
        if response.status_code != 200:
            raise Exception(f"Razorpay API error: {response.text}")
        result = response.json()
        return {
            'gateway': 'razorpay',
            'gateway_txn_id': result['id'],
            'payment_url': f"https://checkout.razorpay.com/v1/checkout?order_id={result['id']}",
            'raw_response': result
        }

    async def _initiate_phonepe_payment(self, transaction_id: str, amount: Decimal, member_id: str) -> Dict:
        """Initiate PhonePe payment"""
        gateway_config = self.gateways['phonepe']
        payload = {
            'merchantId': gateway_config['key'],
            'merchantTransactionId': transaction_id,
            'merchantUserId': member_id,
            'amount': int(amount * 100),  # Convert to paise
            'redirectUrl': f"{settings.base_url}/api/v1/payments/callback",
            'redirectMode': 'POST',
            'callbackUrl': f"{settings.base_url}/api/v1/payments/webhook",
            'paymentInstrument': {'type': 'PAY_PAGE'}
        }
        # Generate checksum
        base64_payload = json.dumps(payload).encode('base64')
        checksum_string = base64_payload + '/pg/v1/pay' + gateway_config['secret']
        checksum = hashlib.sha256(checksum_string.encode()).hexdigest()
        headers = {
            'Content-Type': 'application/json',
            'X-VERIFY': checksum + '###1'
        }
        response = await self.client.post(f"{gateway_config['base_url']}/pay", json={'request': base64_payload}, headers=headers)
        if response.status_code != 200:
            raise Exception(f"PhonePe API error: {response.text}")
        result = response.json()
        return {
            'gateway': 'phonepe',
            'gateway_txn_id': transaction_id,
            'payment_url': result['data']['instrumentResponse']['redirectInfo']['url'],
            'raw_response': result
        }

    def verify_webhook_signature(self, request: PaymentWebhookRequest) -> bool:
        """Verify webhook signature from payment gateway"""
        if request.gateway == 'razorpay':
            return self._verify_razorpay_signature(request)
        elif request.gateway == 'phonepe':
            return self._verify_phonepe_signature(request)
        return False

    def _verify_razorpay_signature(self, request: PaymentWebhookRequest) -> bool:
        """Verify Razorpay webhook signature"""
        expected_signature = hmac.new(settings.payment_webhook_secret.encode(), request.payload.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(request.signature, expected_signature)

    def _verify_phonepe_signature(self, request: PaymentWebhookRequest) -> bool:
        """Verify PhonePe webhook signature"""
        checksum_string = request.payload + settings.payment_webhook_secret
        expected_signature = hashlib.sha256(checksum_string.encode()).hexdigest()
        return hmac.compare_digest(request.signature, expected_signature)

    async def process_payment_webhook(self, request: PaymentWebhookRequest):
        """Process payment webhook asynchronously"""
        try:
            payload_data = json.loads(request.payload)
            if request.gateway == 'razorpay':
                await self._process_razorpay_webhook(payload_data)
            elif request.gateway == 'phonepe':
                await self._process_phonepe_webhook(payload_data)
        except Exception as e:
            logger.error(f"Webhook processing error: {e}")

    async def _process_razorpay_webhook(self, payload: Dict):
        """Process Razorpay webhook"""
        event_type = payload.get('event')
        payment_data = payload.get('payload', {}).get('payment', {})
        transaction_id = payment_data.get('notes', {}).get('receipt')
        gateway_txn_id = payment_data.get('id')
        status = payment_data.get('status')

        if not transaction_id:
            logger.warning("No transaction ID in Razorpay webhook")
            return

        # Map Razorpay status to internal status
        status_mapping = {'captured': 'success', 'failed': 'failed', 'authorized': 'pending'}
        internal_status = status_mapping.get(status, 'pending')

        # Update transaction
        await self._update_transaction_status(transaction_id, internal_status, payload)

    async def _process_phonepe_webhook(self, payload: Dict):
        """Process PhonePe webhook"""
        transaction_data = payload.get('response', {})
        transaction_id = transaction_data.get('merchantTransactionId')
        status = transaction_data.get('state')

        if not transaction_id:
            logger.warning("No transaction ID in PhonePe webhook")
            return

        # Map PhonePe status to internal status
        status_mapping = {'COMPLETED': 'success', 'FAILED': 'failed', 'PENDING': 'pending'}
        internal_status = status_mapping.get(status, 'pending')

        # Update transaction
        await self._update_transaction_status(transaction_id, internal_status, payload)


    async def _update_transaction_status(self, transaction_id: str, status: str, gateway_response: dict):
        """Update transaction status in database and publish status to Redis."""
        try:
            # Use async session correctly
            async with AsyncSession(self.engine) as session:
                stmt = (
                    update(PaymentTransaction)
                    .where(PaymentTransaction.transaction_id == transaction_id)
                    .values(
                        status=status,
                        gateway_response=gateway_response,
                        completed_at=datetime.utcnow() if status in ['success', 'failed'] else None
                    )
                )
                result = await session.execute(stmt)

                if result.rowcount == 0:
                    logger.warning(f"Transaction not found: {transaction_id}")
                    return

                await session.commit()

            # Publish status update event
            await self.redis.publish(
                f"payment_status:{transaction_id}",
                json.dumps({
                    'transaction_id': transaction_id,
                    'status': status,
                    'timestamp': datetime.utcnow().isoformat()
                })
            )

            logger.info(f"Transaction {transaction_id} updated to {status}")

        except Exception as e:
            logger.exception(f"Transaction update error: {e}")


    async def _payment_status_updater(self):
        """Periodically update payment statuses"""
        while True:
            try:
                async with AsyncSession(self.engine) as session:
                    stmt = select(PaymentTransaction).where(PaymentTransaction.status == 'pending').limit(100)
                    result = await session.execute(stmt)
                    pending_transactions = result.scalars().all()

                # Update status for each transaction
                for transaction in pending_transactions:
                    await self._check_transaction_status(transaction)

                await asyncio.sleep(30)  # Sleep for 30 seconds
            except Exception as e:
                logger.error(f"Status updater error: {e}")
                await asyncio.sleep(60)
    

    async def _check_transaction_status(self, transaction: 'PaymentTransaction'):
        """Check transaction status with payment gateway"""
        try:
            # Implementation depends on gateway
            # For now, mark old pending transactions as failed
            if (datetime.utcnow() - transaction.created_at).total_seconds() > 3600:
                await self._update_transaction_status(
                    transaction.transaction_id,
                    'failed',
                    {'reason': 'timeout'}
                )
        except Exception as e:
            logger.error(f"Status check error for {transaction.transaction_id}: {e}")

    async def _auto_settlement_processor(self):
        """Auto-settlement for successful transactions"""
        while True:
            try:
                async with AsyncSession(self.engine) as session:
                    stmt = select(PaymentTransaction).where(PaymentTransaction.status == 'success').limit(1000)
                    result = await session.execute(stmt)
                    successful_transactions = result.scalars().all()

                # Group by member for batch processing
                member_transactions = {}
                for txn in successful_transactions:
                    member_transactions.setdefault(txn.member_id, []).append(txn)

                # Process settlements
                for member_id, transactions in member_transactions.items():
                    await self._settle_member_transactions(member_id, transactions)

                await asyncio.sleep(300)  # Sleep for 5 minutes
            except Exception as e:
                logger.error(f"Settlement processor error: {e}")
                await asyncio.sleep(300)

    async def _settle_member_transactions(self, member_id: str, transactions: List['PaymentTransaction']):
        """Settle transactions for a member"""
        try:
            total_amount = sum(txn.amount for txn in transactions)
            # Update member balance or process payouts
            # Implementation depends on business logic
            logger.info(
                f"Settled {len(transactions)} transactions for member {member_id} totaling ₹{total_amount}"
            )
        except Exception as e:
            logger.error(f"Settlement error for member {member_id}: {e}")
