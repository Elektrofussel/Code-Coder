"""Database connection and migration utilities."""

import os
import json
import fcntl
import uuid
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy.exc import SQLAlchemyError

from .config import DATA_DIR, PROJECTS_FILE, CHAT_HISTORY_DIR
from .models import Base, Project, ChatSession, ChatMessage, Setting

# Default SQLite database
DEFAULT_DB_URL = f"sqlite:///{DATA_DIR / 'coder.db'}"
DATABASE_URL = os.getenv("CODER_DATABASE_URL", DEFAULT_DB_URL)

engine = create_engine(
    DATABASE_URL, 
    echo=False, 
    connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {}
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
MIGRATION_LOCK_FILE = DATA_DIR / ".json_migration.lock"
MIGRATION_SETTING_KEY = "json_migration_v1"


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


@contextmanager
def _migration_lock():
    """Serialize JSON-to-DB migration across concurrent process starts."""
    MIGRATION_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with MIGRATION_LOCK_FILE.open("w", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _parse_datetime(dt_value):
    """Parse datetime from various formats."""
    if dt_value is None:
        return datetime.now(timezone.utc)
    if isinstance(dt_value, datetime):
        return dt_value
    if isinstance(dt_value, (int, float)):
        return datetime.fromtimestamp(dt_value, tz=timezone.utc)
    # Try ISO format
    try:
        return datetime.fromisoformat(dt_value.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        return datetime.now(timezone.utc)


def _legacy_session_id(project_id: str) -> str:
    """Build a deterministic UUID-sized id for imported legacy chat sessions."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"legacy-chat:{project_id or 'orphan'}"))


def _get_migration_setting(db):
    return db.get(Setting, MIGRATION_SETTING_KEY)


def _mark_migration_complete(db) -> None:
    marker = _get_migration_setting(db)
    if marker is None:
        marker = Setting(key=MIGRATION_SETTING_KEY, value=datetime.now(timezone.utc).isoformat())
        db.add(marker)
    else:
        marker.value = datetime.now(timezone.utc).isoformat()


def _get_or_create_project(db, proj_data: dict) -> tuple[Project, bool]:
    project_id = str(proj_data.get("id") or "").strip() or None
    project_path = str(proj_data.get("path", proj_data.get("root", "")) or "").strip()

    project = db.get(Project, project_id) if project_id else None
    if project is None and project_path:
        project = db.query(Project).filter(Project.path == project_path).first()

    created = project is None
    if created:
        project = Project(id=project_id or str(uuid.uuid4()))
        db.add(project)

    project.name = proj_data.get("name", "") or project.name or ""
    project.description = proj_data.get("description")
    project.path = project_path or project.path or ""
    project.status = "active" if proj_data.get("isActive", False) else (project.status or "inactive")
    project.language = proj_data.get("language")
    project.created_at = _parse_datetime(proj_data.get("lastAccessed"))
    project.updated_at = _parse_datetime(proj_data.get("lastAccessed"))
    project.tags = proj_data.get("tags", [])
    return project, created


def _find_legacy_chat_session(db, project_id: str | None) -> ChatSession | None:
    new_id = _legacy_session_id(project_id or "")
    old_id = f"{project_id}_legacy" if project_id else None
    session = db.get(ChatSession, new_id)
    if session is not None:
        return session
    if old_id:
        session = db.get(ChatSession, old_id)
        if session is not None:
            return session
    query = db.query(ChatSession).filter(ChatSession.title == "Legacy Chat Session")
    if project_id:
        query = query.filter(ChatSession.project_id == project_id)
    else:
        query = query.filter(ChatSession.project_id.is_(None))
    return query.first()


def migrate_from_json():
    """Migrate data from JSON files to database.
    
    This should be called once on first startup.
    """
    with _migration_lock():
        with get_db() as db:
            marker = _get_migration_setting(db)
            if marker is not None:
                print("[DB] JSON migration already marked complete, skipping migration")
                return

            print("[DB] Starting JSON to DB migration...")
            migrated_projects = 0
            migrated_chat_sessions = 0
            migrated_messages = 0

            if PROJECTS_FILE.exists():
                try:
                    with open(PROJECTS_FILE, encoding="utf-8") as f:
                        data = json.load(f)
                    projects = data.get("projects", [])
                    for proj_data in projects:
                        try:
                            _, created = _get_or_create_project(db, proj_data)
                            if created:
                                migrated_projects += 1
                        except Exception as e:
                            print(f"[DB] Failed to migrate project {proj_data.get('id', 'unknown')}: {e}")
                    db.flush()
                    print(f"[DB] Migrated {migrated_projects} new projects ({len(projects)} entries processed)")
                except (json.JSONDecodeError, OSError) as e:
                    print(f"[DB] Failed to read projects file: {e}")

            if CHAT_HISTORY_DIR.exists():
                for chat_file in CHAT_HISTORY_DIR.glob("*.jsonl"):
                    try:
                        project_id = chat_file.stem
                        project_exists = db.query(Project).filter(Project.id == project_id).first() is not None
                        session = _find_legacy_chat_session(db, project_id if project_exists else None)
                        if session is None:
                            session = ChatSession(
                                id=_legacy_session_id(project_id),
                                project_id=project_id if project_exists else None,
                                agent_type='chat',
                                created_at=datetime.now(timezone.utc),
                                title='Legacy Chat Session'
                            )
                            db.add(session)
                            db.flush()
                            migrated_chat_sessions += 1

                        existing_messages = db.query(ChatMessage).filter(ChatMessage.session_id == session.id).count()
                        if existing_messages:
                            continue

                        with open(chat_file, "r", encoding="utf-8") as f:
                            for line in f:
                                line = line.strip()
                                if not line:
                                    continue
                                try:
                                    msg_data = json.loads(line)
                                    message = ChatMessage(
                                        session_id=session.id,
                                        role=msg_data.get('role', 'user'),
                                        content=msg_data.get('content', ''),
                                        timestamp=_parse_datetime(msg_data.get('timestamp')),
                                        tokens_used=msg_data.get('tokens_used')
                                    )
                                    db.add(message)
                                    migrated_messages += 1
                                except (json.JSONDecodeError, KeyError) as e:
                                    print(f"[DB] Failed to parse message in {chat_file}: {e}")
                                    continue
                    except Exception as e:
                        print(f"[DB] Failed to migrate {chat_file}: {e}")

                print(
                    f"[DB] Migrated {migrated_chat_sessions} new chat sessions "
                    f"with {migrated_messages} new messages"
                )

            _mark_migration_complete(db)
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
