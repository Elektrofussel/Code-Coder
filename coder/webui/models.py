"""Database models for Code-Coder WebUI."""

from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, DateTime, Text, Boolean, ForeignKey, JSON
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Project(Base):
    """Project entity."""
    __tablename__ = 'projects'
    
    id = Column(String(36), primary_key=True)  # UUID
    name = Column(String(255), nullable=False)
    description = Column(Text)
    path = Column(String(512), nullable=False)
    status = Column(String(50), default='active')
    language = Column(String(50))
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    tags = Column(JSON, default=list)
    
    # Relationships
    chats = relationship("ChatSession", back_populates="project", cascade="all, delete-orphan")


class ChatSession(Base):
    """Chat session entity."""
    __tablename__ = 'chat_sessions'
    
    id = Column(String(36), primary_key=True)
    project_id = Column(String(36), ForeignKey('projects.id'), nullable=True, index=True)
    agent_type = Column(String(50), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    title = Column(String(255))
    
    # Relationships
    project = relationship("Project", back_populates="chats")
    messages = relationship("ChatMessage", back_populates="session", cascade="all, delete-orphan")


class ChatMessage(Base):
    """Individual chat message."""
    __tablename__ = 'chat_messages'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(36), ForeignKey('chat_sessions.id'), nullable=False, index=True)
    role = Column(String(20), nullable=False)  # 'user' or 'assistant'
    content = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    tokens_used = Column(Integer)
    
    # Relationships
    session = relationship("ChatSession", back_populates="messages")


class AuditLog(Base):
    """Audit log entry."""
    __tablename__ = 'audit_logs'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    action = Column(String(100), nullable=False, index=True)
    user = Column(String(255))
    ip_address = Column(String(45))
    details = Column(JSON)


class Setting(Base):
    """Application settings."""
    __tablename__ = 'settings'
    
    key = Column(String(100), primary_key=True)
    value = Column(Text)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
