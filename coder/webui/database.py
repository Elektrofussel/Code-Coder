"""Database connection and migration utilities."""

import os
import json
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy.exc import SQLAlchemyError

from .config import DATA_DIR, PROJECTS_FILE, CHAT_HISTORY_DIR
from .models import Base, Project, ChatSession, ChatMessage

# Default SQLite database
DEFAULT_DB_URL = f"sqlite:///{DATA_DIR / 'coder.db'}"
DATABASE_URL = os.getenv("CODER_DATABASE_URL", DEFAULT_DB_URL)

engine = create_engine(
    DATABASE_URL, 
    echo=False, 
    connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {}
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@contextmanager
def get_db():
    """Get database session context manager."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    finally:
        db.close()


def init_database():
    """Initialize database tables."""
    Base.metadata.create_all(bind=engine)


def _parse_datetime(dt_value):
    """Parse datetime from various formats."""
    if dt_value is None:
        return datetime.utcnow()
    if isinstance(dt_value, datetime):
        return dt_value
    if isinstance(dt_value, (int, float)):
        return datetime.utcfromtimestamp(dt_value)
    # Try ISO format
    try:
        return datetime.fromisoformat(dt_value.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        return datetime.utcnow()


def migrate_from_json():
    """Migrate data from JSON files to database.
    
    This should be called once on first startup.
    """
    with get_db() as db:
        # Check if already migrated
        if db.query(Project).first() is not None:
            print("[DB] Database already contains data, skipping migration")
            return
        
        print("[DB] Starting JSON to DB migration...")
        
        # Migrate projects from project_registry JSON format
        if PROJECTS_FILE.exists():
            try:
                with open(PROJECTS_FILE, encoding="utf-8") as f:
                    data = json.load(f)
                
                projects = data.get("projects", [])
                for proj_data in projects:
                    try:
                        project = Project(
                            id=proj_data.get('id'),
                            name=proj_data.get('name', ''),
                            description=proj_data.get('description'),
                            path=proj_data.get('path', proj_data.get('root', '')),
                            status='active' if proj_data.get('isActive', False) else 'inactive',
                            language=proj_data.get('language'),
                            created_at=_parse_datetime(proj_data.get('lastAccessed')),
                            updated_at=_parse_datetime(proj_data.get('lastAccessed')),
                            tags=proj_data.get('tags', [])
                        )
                        db.add(project)
                    except Exception as e:
                        print(f"[DB] Failed to migrate project {proj_data.get('id', 'unknown')}: {e}")
                
                print(f"[DB] Migrated {len(projects)} projects")
            except (json.JSONDecodeError, OSError) as e:
                print(f"[DB] Failed to read projects file: {e}")
        
        # Migrate chat sessions from JSONL files
        if CHAT_HISTORY_DIR.exists():
            chat_count = 0
            message_count = 0
            
            for chat_file in CHAT_HISTORY_DIR.glob("*.jsonl"):
                try:
                    project_id = chat_file.stem
                    
                    # Check if this is a valid project
                    project_exists = db.query(Project).filter(Project.id == project_id).first() is not None
                    
                    # Create a chat session for this project
                    session_id = f"{project_id}_legacy"
                    session = ChatSession(
                        id=session_id,
                        project_id=project_id if project_exists else None,
                        agent_type='chat',
                        created_at=datetime.utcnow(),
                        title='Legacy Chat Session'
                    )
                    db.add(session)
                    
                    # Read messages from JSONL file
                    with open(chat_file, "r", encoding="utf-8") as f:
                        for line in f:
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                msg_data = json.loads(line)
                                message = ChatMessage(
                                    session_id=session_id,
                                    role=msg_data.get('role', 'user'),
                                    content=msg_data.get('content', ''),
                                    timestamp=_parse_datetime(msg_data.get('timestamp')),
                                    tokens_used=msg_data.get('tokens_used')
                                )
                                db.add(message)
                                message_count += 1
                            except (json.JSONDecodeError, KeyError) as e:
                                print(f"[DB] Failed to parse message in {chat_file}: {e}")
                                continue
                    
                    chat_count += 1
                except Exception as e:
                    print(f"[DB] Failed to migrate {chat_file}: {e}")
            
            print(f"[DB] Migrated {chat_count} chat sessions with {message_count} messages")
        
        print("[DB] Migration complete!")


def get_database_status():
    """Get database connection and migration status."""
    try:
        with get_db() as db:
            # Check if tables exist by querying
            project_count = db.query(Project).count()
            session_count = db.query(ChatSession).count()
            message_count = db.query(ChatMessage).count()
            
            return {
                "connected": True,
                "type": "sqlite" if "sqlite" in DATABASE_URL else "postgresql",
                "url": DATABASE_URL.replace("//", "//***@") if "@" in DATABASE_URL else DATABASE_URL,
                "migrated": project_count > 0 or session_count > 0,
                "counts": {
                    "projects": project_count,
                    "chat_sessions": session_count,
                    "chat_messages": message_count
                }
            }
    except SQLAlchemyError as e:
        return {
            "connected": False,
            "error": str(e),
            "type": "sqlite" if "sqlite" in DATABASE_URL else "postgresql"
        }
