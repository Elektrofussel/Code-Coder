def _run_boss_chat_tui() -> str:
    """Run the boss chat TUI with scrollable content, rich formatting, and editable prompt input."""
    from .orchestrator import write_boss_chat_in, _stop_boss_chat_agent
    from rich.console import Console
    from rich.text import Text
    from rich.panel import Panel
    from rich.table import Table
    from rich.syntax import Syntax
    import shutil
    import time as time_module
    import re

    cfg = load_cfg()
    if not cfg:
        return 'No config - run coder setup first'
    state = get_state()
    project_root = _configured_project_root(cfg, state=state)

    if not project_root.exists():
        return f'Workspace nicht gefunden: {project_root}\nBitte zuerst coder init ausfuehren.'

    coder_dir = project_root / '.coder'
    coder_dir.mkdir(exist_ok=True)

    history_file = coder_dir / BOSS_CHAT_HISTORY_FILE
    chat_out_file = coder_dir / BOSS_CHAT_OUT_FILE
    state_file = coder_dir / 'boss_chat_state.json'

    console = Console()
    term_width = shutil.get_terminal_size().columns
    content_width = min(term_width - 4, 100)

    # Scroll state
    scroll_offset = 0
    visible_lines_count = 0

    def load_history() -> list[tuple[str, str]]:
        if not history_file.exists():
            return []
        entries: list[tuple[str, str]] = []
        try:
            for line in history_file.read_text(encoding='utf-8', errors='ignore').splitlines():
                parsed = _parse_boss_chat_history_line(line)
                if parsed is not None:
                    entries.append(parsed)
        except Exception:
            return []
        return entries

    def load_chat_phase() -> str:
        if state_file.exists():
            try:
                import json
                state = json.loads(state_file.read_text(encoding='utf-8'))
                return state.get('phase', 'initial')
            except Exception:
                pass
        return 'initial'

    phase_names = {
        'initial': 'Projekt-Start',
        'requirements': 'Anforderungen sammeln',
        'structure': 'Struktur planen',
        'planning': 'Arbeitspakete definieren',
        'ready': 'Bereit zum Start',
        'executing': 'Umsetzung läuft'
    }

    def parse_markdown_table(text: str) -> tuple[Table | None, str]:
        """Parse markdown table and return (Table, remaining_text) or (None, original_text)."""
        table_pattern = r'\|([^\n]+)\|\n\|[-:\s|]+\|\n((?:\|[^\n]+\|\n?)*)'
        match = re.search(table_pattern, text)
        if not match:
            return None, text
        
        header_line = match.group(1).strip()
        rows_text = match.group(2).strip()
        
        headers = [h.strip() for h in header_line.split('|') if h.strip()]
        if not headers:
            return None, text
        
        table = Table(*headers, box=None, padding=(0, 1))
        
        for row_line in rows_text.split('\n'):
            row_line = row_line.strip()
            if row_line.startswith('|') and row_line.endswith('|'):
                cells = [c.strip() for c in row_line[1:-1].split('|')]
                if len(cells) == len(headers):
                    table.add_row(*cells)
        
        remaining = text[:match.start()] + text[match.end():]
        return table, remaining.strip()

    def parse_code_blocks(text: str) -> list[tuple[str, str | Syntax]]:
        """Parse text and code blocks, returning list of (type, content)."""
        parts = []
        code_pattern = r'```(\w+)?\n(.*?)```'
        last_end = 0
        
        for match in re.finditer(code_pattern, text, re.DOTALL):
            # Add text before code block
            if match.start() > last_end:
                text_part = text[last_end:match.start()].strip()
                if text_part:
                    parts.append(('text', text_part))
            
            # Add code block
            lang = match.group(1) or 'text'
            code = match.group(2)
            syntax = Syntax(code, lang, theme='monokai', line_numbers=False, word_wrap=True)
            parts.append(('code', syntax))
            last_end = match.end()
        
        # Add remaining text
        if last_end < len(text):
            text_part = text[last_end:].strip()
            if text_part:
                parts.append(('text', text_part))
        
        if not parts:
            parts.append(('text', text))
        
        return parts

    def wrap_text_to_width(text: str, width: int, prefix: str = '') -> list[str]:
        """Wrap text to fit within width, returning list of lines."""
        if not text:
            return [prefix] if prefix else []
        
        lines = []
        prefix_len = len(prefix)
        available_width = width - prefix_len
        words = text.split()
        current = prefix
        
        for word in words:
            if len(current) + len(word) + 1 > width:
                if current != prefix:
                    lines.append(current)
                    current = ' ' * prefix_len + word
                else:
                    lines.append(prefix + word[:available_width])
                    current = prefix
            else:
                current += ' ' + word if current != prefix else word
        
        if current.strip() and current != prefix:
            lines.append(current)
        elif not lines and prefix:
            lines.append(prefix)
        
        return lines or [prefix] if prefix else []

    def build_message_lines(role: str, message: str, width: int) -> list[tuple[str, str | Syntax | Table]]:
        """Build rendered lines for a message with proper formatting."""
        lines: list[tuple[str, str | Syntax | Table]] = []
        
        # Add separator line between messages
        lines.append(('separator', '─' * min(width, content_width - 4)))
        
        if role == 'User':
            # User messages: blue background, "You:" prefix
            prefix = 'You: '
            style = 'bold white on blue'
            
            # Header line with background
            lines.append(('header', Text(prefix, style=style)))
            
            # Wrap message content
            content_lines = wrap_text_to_width(message, width - 4, '  ')
            for line in content_lines:
                lines.append(('user', Text(line, style='white on blue')))
                
        elif role == 'Boss':
            # Boss messages: green background, "Boss:" prefix
            prefix = 'Boss: '
            
            # Header line
            lines.append(('header', Text(prefix, style='bold white on green')))
            
            # Check for markdown table
            table, remaining_text = parse_markdown_table(message)
            
            if table:
                lines.append(('table', table))
                message = remaining_text
            
            # Parse and render content (code blocks and text)
            parts = parse_code_blocks(message)
            
            for part_type, part_content in parts:
                if part_type == 'code':
                    lines.append(('code', part_content))
                else:
                    content_lines = wrap_text_to_width(str(part_content), width - 4, '  ')
                    for line in content_lines:
                        lines.append(('boss', Text(line, style='white on green')))
        else:
            # System messages
            lines.append(('system', Text(message, style='dim')))
        
        return lines

    def build_panel(phase: str, entries: list[tuple[str, str]], waiting: bool = False, status: str = '') -> tuple[Panel, int]:
        """Build the chat panel with scrollable content. Returns (Panel, total_content_lines)."""
        nonlocal visible_lines_count
        
        header_lines = []
        footer_lines = []
        content_lines: list[tuple[str, str | Text | Syntax | Table]] = []
        
        # Header
        header = f'BOSS CHAT  |  Phase: {phase_names.get(phase, phase)}  |  Workspace: {project_root.name}'
        header_lines.append(('header', Text(header, style='bold white on blue')))
        header_lines.append(('separator', Text('─' * (content_width - 4), style='dim blue')))
        
        # Build message lines
        message_lines: list[tuple[str, str | Text | Syntax | Table]] = []
        for role, message in entries:
            msg_lines = build_message_lines(role, message, content_width - 4)
            message_lines.extend(msg_lines)
        
        # Calculate visible area
        term_height = shutil.get_terminal_size().lines
        header_height = len(header_lines) + 2  # +2 for panel borders
        footer_height = 4  # Status/hint area + separator
        max_visible = max(10, term_height - header_height - footer_height - 3)
        visible_lines_count = max_visible
        
        total_message_lines = len(message_lines)
        
        # Apply scroll offset
        start_idx = max(0, min(scroll_offset, total_message_lines - max_visible))
        end_idx = min(start_idx + max_visible, total_message_lines)
        
        if total_message_lines <= max_visible:
            visible_messages = message_lines
            start_idx = 0
        else:
            visible_messages = message_lines[start_idx:end_idx]
        
        # Combine all lines
        all_lines = header_lines + visible_messages
        
        # Footer separator
        all_lines.append(('separator', Text('─' * (content_width - 4), style='dim blue')))
        
        # Status/hint area
        if status:
            all_lines.append(('status', Text(status, style='yellow')))
        elif waiting:
            all_lines.append(('status', Text('Boss denkt nach...', style='dim italic')))
        
        if phase in ['initial', 'requirements']:
            hint = 'Beschreibe dein Projekt (oder "exit" zum Beenden, ESC/q zum Schliessen)'
        elif phase == 'ready':
            hint = 'Tippe "ja" zum Starten (oder "exit", ESC/q zum Schliessen)'
        else:
            hint = 'Tippe deine Nachricht (oder "exit", ESC/q zum Schliessen)'
        all_lines.append(('hint', Text(hint, style='dim italic')))
        
        # Scroll indicator if needed
        if total_message_lines > max_visible:
            scroll_info = f' [↑{start_idx} | ↓{total_message_lines - end_idx}] '
            all_lines.append(('scroll', Text(scroll_info, style='dim blue')))
        
        # Build final text
        rich_texts = []
        for line_type, line_content in all_lines:
            if isinstance(line_content, (Text, Syntax, Table)):
                rich_texts.append(line_content)
            else:
                rich_texts.append(Text(str(line_content)))
        
        panel = Panel(Text('\n').join(rich_texts), title='Boss Chat', border_style='bright_blue')
        return panel, total_message_lines

    history_entries = load_history()
    last_out_mtime = chat_out_file.stat().st_mtime if chat_out_file.exists() else 0.0
    last_history_mtime = history_file.stat().st_mtime if history_file.exists() else 0.0
    chat_cmds = coder_dir / 'boss_commands.md'
    last_cmds_mtime = chat_cmds.stat().st_mtime if chat_cmds.exists() else 0.0

    def redraw(entries: list[tuple[str, str]], waiting: bool = False, status: str = '') -> None:
        console.clear(home=True)
        panel, _ = build_panel(load_chat_phase(), entries, waiting=waiting, status=status)
        console.print(panel)

    def handle_scroll_command(cmd: str) -> bool:
        """Handle scroll commands. Returns True if command was handled."""
        nonlocal scroll_offset
        
        if cmd == 'scroll_up':
            scroll_offset = max(0, scroll_offset - 1)
            return True
        elif cmd == 'scroll_down':
            scroll_offset = max(0, scroll_offset + 1)
            return True
        elif cmd == 'page_up':
            scroll_offset = max(0, scroll_offset - visible_lines_count // 2)
            return True
        elif cmd == 'page_down':
            scroll_offset = max(0, scroll_offset + visible_lines_count // 2)
            return True
        elif cmd == 'scroll_top':
            scroll_offset = 0
            return True
        elif cmd == 'scroll_bottom':
            scroll_offset = 999999  # Will be clamped in build_panel
            return True
        return False

    def parse_boss_command(text: str) -> dict | None:
        """Parse /run, /parallel commands from text OR detect natural language triggers."""
        text_lower = text.lower()
        
        # Explicit commands first
        for line in text.splitlines():
            line = line.strip()
            if line.startswith('/run ') or line == '/run':
                parts = line.split()
                loops = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 3
                return {'cmd': 'run', 'loops': loops, 'source': 'explicit'}
            elif line.startswith('/parallel ') or line == '/parallel':
                parts = line.split()
                max_p = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 2
                workers = parts[2] if len(parts) > 2 else ''
                return {'cmd': 'parallel', 'max': max_p, 'workers': workers, 'source': 'explicit'}
        
        # Natural language triggers for autonomous execution
        start_triggers = [
            'beginne mit der umsetzung',
            'starte die umsetzung',
            'los gehts',
            'fang an',
            'starte jetzt',
            'ja, starte',
            'bitte umsetzen',
            'implementiere das',
            'mach das',
            'go for it',
            'ja, los',
        ]
        
        for trigger in start_triggers:
            if trigger in text_lower:
                # Determine complexity for auto-decision
                complexity = 'medium'
                if any(kw in text_lower for kw in ['parallel', 'mehrere', 'gleichzeitig', 'schnell', 'großes projekt']):
                    complexity = 'high'
                elif any(kw in text_lower for kw in ['einfach', 'klein', 'nur eine', 'nur ein']):
                    complexity = 'low'
                
                return {'cmd': 'auto', 'trigger': trigger, 'complexity': complexity, 'source': 'natural'}
        
        return None

    def check_and_execute_command() -> tuple[bool, str]:
        """Check for boss commands and execute them. Returns (executed, status_message)."""
        nonlocal last_cmds_mtime
        if not chat_cmds.exists():
            return False, ''
        try:
            # BUGFIX: Read file atomically BEFORE checking mtime to avoid TOCTOU race
            # Read content first
            try:
                content = chat_cmds.read_text(encoding='utf-8', errors='ignore').strip()
            except Exception:
                return False, ''
            
            # Check mtime AFTER reading (to detect if file changed during read)
            try:
                current_mtime = chat_cmds.stat().st_mtime
            except Exception:
                return False, ''
                
            if current_mtime == last_cmds_mtime or not content:
                return False, ''
            
            # Update mtime tracking
            last_cmds_mtime = current_mtime
            
            # Clear command file AFTER successfully reading and BEFORE processing
            # This ensures we don't lose commands if read fails
            try:
                chat_cmds.write_text('', encoding='utf-8')
            except Exception:
                # If we can't clear the file, we might process the same command again
                # But that's better than losing a command
                pass
            
            # Parse first command
            lines = content.splitlines()
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                cmd = parts[0].lower()
                
                if cmd == '/run':
                    loops = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 3
                    # Start the run
                    status_msg, rc = _start_code_run(
                        max_loops=loops,
                        warmup_mode='off',
                        parallel_enabled=False
                    )
                    if rc is not None and rc != 0:
                        return True, f'⚠️ Run beendet mit Fehler (RC={rc}): {status_msg}'
                    return True, f'✅ Run gestartet ({loops} loops): {status_msg}'
                
                elif cmd == '/parallel':
                    max_p = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 2
                    workers = parts[2] if len(parts) > 2 else ''
                    # Start parallel run
                    status_msg, rc = _start_code_run(
                        max_loops=max_p,
                        warmup_mode='off',
                        parallel_enabled=True,
                        max_parallel=max_p,
                        workers=workers
                    )
                    if rc is not None and rc != 0:
                        return True, f'⚠️ Parallel-Run beendet mit Fehler (RC={rc}): {status_msg}'
                    return True, f'✅ Parallel-Run gestartet ({max_p} workers{workers and f": {workers}"}): {status_msg}'
                
                elif cmd == '/auto':
                    # AUTONOMOUS MODE: Boss decides parameters
                    complexity = parts[1] if len(parts) > 1 else 'medium'
                    
                    # Decision logic based on complexity
                    if complexity == 'high':
                        loops = 5
                        parallel = True
                        max_workers = 4
                        workers_cfg = ''  # Use default from config
                        strategy = 'Parallel (4 Workers)'
                    elif complexity == 'low':
                        loops = 2
                        parallel = False
                        max_workers = 0
                        workers_cfg = ''
                        strategy = 'Single Coder'
                    else:  # medium
                        loops = 3
                        parallel = True
                        max_workers = 2
                        workers_cfg = ''
                        strategy = 'Parallel (2 Workers)'
                    
                    status_msg, rc = _start_code_run(
                        max_loops=loops,
                        warmup_mode='off',
                        parallel_enabled=parallel,
                        max_parallel=max_workers,
                        workers=workers_cfg
                    )
                    if rc is not None and rc != 0:
                        return True, f'⚠️ Auto-Run beendet mit Fehler (RC={rc}): {status_msg}'
                    return True, f'✅ Auto-Run gestartet ({strategy}, {loops} loops): {status_msg}'
                
                elif cmd == '/status':
                    # Read current status from state
                    try:
                        status = get_state().get('status', 'unknown')
                        return True, f'📊 Aktueller Status: {status}'
                    except Exception:
                        return True, '📊 Status: Nicht verfügbar'
                
                elif cmd == '/stop':
                    _stop_boss_chat_agent()
                    return True, '🛑 Stop signalisiert'
                    
        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            return False, f'❌ Fehler bei Kommando-Ausführung: {e}\n{error_detail[:200]}'
        return False, ''

    # Initial draw
    redraw(history_entries)

    try:
        while True:
            try:
                user_input = _prompt_boss_chat_input('> ')
            except (KeyboardInterrupt, EOFError):
                _stop_boss_chat_agent()
                break

            # Handle scroll commands from special input
            if user_input.startswith('\x01'):
                # Scroll command encoded
                cmd = user_input[1:]
                if handle_scroll_command(cmd):
                    redraw(history_entries)
                    continue
            
            # Check for special scroll key sequences that might come through
            if user_input in ('\x1b[A', '\x1bOA'):  # Up arrow
                handle_scroll_command('scroll_up')
                redraw(history_entries)
                continue
            elif user_input in ('\x1b[B', '\x1bOB'):  # Down arrow
                handle_scroll_command('scroll_down')
                redraw(history_entries)
                continue
            elif user_input == '\x1b[5~':  # Page Up
                handle_scroll_command('page_up')
                redraw(history_entries)
                continue
            elif user_input == '\x1b[6~':  # Page Down
                handle_scroll_command('page_down')
                redraw(history_entries)
                continue

            if user_input.strip().lower() in ('exit', 'quit', 'q', 'leave'):
                _stop_boss_chat_agent()
                break

            if user_input.strip():
                history_entries.append(('User', user_input))
                write_boss_chat_in(project_root, user_input)
                # Reset scroll to bottom on new message
                scroll_offset = 999999

            redraw(history_entries, waiting=True)

            max_wait = 120  # 2 minutes max
            waited = 0
            got_response = False
            command_executed = False

            while waited < max_wait:
                time_module.sleep(0.5)
                waited += 0.5

                # Check for boss commands (for execution)
                cmd_executed, cmd_status = check_and_execute_command()
                if cmd_executed:
                    command_executed = True
                    redraw(history_entries, status=cmd_status)
                    break
                
                # Also check boss response for natural language triggers
                # BUGFIX: Check mtime BEFORE reading to avoid TOCTOU race
                if chat_out_file.exists():
                    try:
                        current_mtime = chat_out_file.stat().st_mtime
                        if current_mtime != last_out_mtime:
                            # File changed, now read it
                            boss_response = chat_out_file.read_text(encoding='utf-8', errors='ignore')
                            nl_command = parse_boss_command(boss_response)
                            if nl_command and nl_command.get('source') == 'natural':
                                # Natural language trigger detected! Write /auto command
                                complexity = nl_command.get('complexity', 'medium')
                                chat_cmds.write_text(f'/auto {complexity}', encoding='utf-8')
                                last_cmds_mtime = 0  # Force re-read
                                continue  # Loop will pick it up immediately
                            # Update tracking after successful read
                            last_out_mtime = current_mtime
                            history_entries = load_history()
                            if history_file.exists():
                                last_history_mtime = history_file.stat().st_mtime
                            if history_entries:
                                got_response = True
                                scroll_offset = 999999  # Scroll to bottom on new response
                                break
                    except Exception:
                        pass

                if history_file.exists():
                    try:
                        current_history_mtime = history_file.stat().st_mtime
                        if current_history_mtime != last_history_mtime:
                            last_history_mtime = current_history_mtime
                            history_entries = load_history()
                    except Exception:
                        pass

            if not command_executed:
                redraw(history_entries)
                if not got_response and waited >= max_wait:
                    redraw(history_entries, status='Keine Antwort vom Boss (Timeout)')

    except KeyboardInterrupt:
        _stop_boss_chat_agent()

    return 'boss chat closed'
