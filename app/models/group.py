# Group model for managing:

# Group ID

# Capacity

# Current members

# Status (waiting, active, merged, etc.)


from enum import Enum
from typing import List

class GroupStatus(Enum):
    WAITING = "waiting"
    ACTIVE = "active" 
    MERGED = "merged"

class Group:
    def __init__(self, group_id: str, capacity: int):
        self.group_id = group_id
        self.capacity = capacity
        self.members = []
        
        self.status = GroupStatus.WAITING
        
        
    def add_member(self, member_id: str) -> bool:
        if len(self.members) < self.capacity:
            self.members.append(member_id)
            return True
        return False
    
    
        
    def remove_member(self, member_id: str) -> bool:
        if member_id in self.members:
            self.members.remove(member_id)
            return True
        return False


    def get_available_spots(self) -> int:
        return self.capacity - len(self.members)
      
        
    def update_status(self, new_status: GroupStatus):
        self.status = new_status
        
    def is_full(self) -> bool:
        return len(self.members) >= self.capacity
    
    def get_members(self) -> List[str]:
        return self.members
    

    def get_group_id(self) -> str:
        return self.group_id
    
    def get_capacity(self) -> int:
        return self.capacity
    
    def get_status(self) -> GroupStatus:
        return self.status
    

    def __str__(self) -> str:
        return f"Group ID: {self.group_id}, Capacity: {self.capacity}, Members: {self.members}, Status: {self.status.value}"
    
    def __repr__(self) -> str:
        return self.__str__()
    
    def __eq__(self, other) -> bool:
        if isinstance(other, Group):
            return self.group_id == other.group_id
        return False
    
    def __hash__(self) -> int:
        return hash(self.group_id)


    def __lt__(self, other) -> bool:
        if isinstance(other, Group):
            return self.capacity < other.capacity
        return False
    
    def __gt__(self, other) -> bool:
        if isinstance(other, Group):
            return self.capacity > other.capacity
        return False
    
    def __le__(self, other) -> bool:
        if isinstance(other, Group):
            return self.capacity <= other.capacity
        return False
    

    def __ge__(self, other) -> bool:
        if isinstance(other, Group):
            return self.capacity >= other.capacity
        return False                                                                                                                                                                                                             o
