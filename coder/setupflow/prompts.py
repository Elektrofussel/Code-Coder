from __future__ import annotations

import subprocess
import sys
import termios
import tty


def ask(
    prompt: str,
    default: str = '',
    *,
    has_whiptail: bool,
    capture,
    input_fn=input,
) -> str:
    if has_whiptail:
        value = capture(['--title', 'coder setup', '--inputbox', prompt, '10', '90', default])
        return value or default
    value = input_fn(f"{prompt}" + (f" [{default}]" if default else '') + ': ').strip()
    return value or default


def masked_input(prompt: str, *, stdin=None, stdout=None) -> str:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    stdout.write(f"{prompt}: ")
    stdout.flush()
    fd = stdin.fileno()
    old = termios.tcgetattr(fd)
    chars: list[str] = []
    try:
        tty.setraw(fd)
        while True:
            ch = stdin.read(1)
            if ch in ('\n', '\r'):
                stdout.write('\n')
                break
            if ch == '\x03':
                raise KeyboardInterrupt
            if ch in ('\x08', '\x7f'):
                if chars:
                    chars.pop()
                    stdout.write('\b \b')
                    stdout.flush()
                continue
            chars.append(ch)
            stdout.write('*')
            stdout.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    return ''.join(chars).strip()


def ask_secret(prompt: str, *, ask_fn, masked_input_fn, stdin=None, stdout=None) -> str:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    if not stdin.isatty() or not stdout.isatty():
        return ask_fn(prompt)
    return masked_input_fn(prompt)


def ask_yes_no(
    prompt: str,
    default: bool = True,
    *,
    has_whiptail: bool,
    call_fn=subprocess.call,
    input_fn=input,
) -> bool:
    if has_whiptail:
        args = ['whiptail', '--title', 'coder setup', '--yesno', prompt, '10', '90']
        if not default:
            args.insert(3, '--defaultno')
        return call_fn(args) == 0
    default_text = 'Y/n' if default else 'y/N'
    value = input_fn(f"{prompt} [{default_text}]: ").strip().lower()
    if not value:
        return default
    return value in ('y', 'yes', 'j', 'ja')


def choose(
    prompt: str,
    options: list[str],
    default: str,
    *,
    has_whiptail: bool,
    capture,
    ask_fn,
) -> str:
    if has_whiptail:
        items = []
        for option in options:
            items.extend([option, '(default)' if option == default else ''])
        value = capture(['--title', 'coder setup', '--menu', prompt, '18', '90', '8', *items])
        return value if value in options else default
    return ask_fn(prompt, default)


def choose_with_arrows(
    prompt: str,
    options: list[str],
    default: str,
    *,
    ask_fn,
    stdin=None,
    stdout=None,
) -> str:
    choices = options[:]
    if default and default not in choices:
        choices.insert(0, default)

    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    if not stdin.isatty() or not stdout.isatty():
        return ask_fn(prompt, default if default else choices[0])

    try:
        import curses

        def _menu(stdscr):
            idx = choices.index(default) if default in choices else 0
            curses.curs_set(0)
            stdscr.keypad(True)
            while True:
                stdscr.erase()
                height, width = stdscr.getmaxyx()
                stdscr.addnstr(0, 0, prompt, max(1, width - 1), curses.A_BOLD)
                for row, opt in enumerate(choices, start=2):
                    style = curses.A_REVERSE if (row - 2) == idx else curses.A_NORMAL
                    stdscr.addnstr(row, 0, opt, max(1, width - 1), style)
                hint = 'Pfeiltasten waehlen, Enter bestaetigt.'
                stdscr.addnstr(min(height - 1, len(choices) + 3), 0, hint, max(1, width - 1), curses.A_DIM)
                stdscr.refresh()

                key = stdscr.getch()
                if key in (curses.KEY_UP, ord('k'), ord('K')):
                    idx = (idx - 1) % len(choices)
                elif key in (curses.KEY_DOWN, ord('j'), ord('J')):
                    idx = (idx + 1) % len(choices)
                elif key in (curses.KEY_ENTER, 10, 13):
                    return choices[idx]

        return curses.wrapper(_menu)
    except Exception:
        pass

    hint = 'Pfeiltasten waehlen, Enter bestaetigt.'
    lines = 2 + len(choices)
    fd = stdin.fileno()
    old = termios.tcgetattr(fd)
    first = True
    idx = choices.index(default) if default in choices else 0

    def render() -> None:
        nonlocal first
        if not first:
            stdout.write(f'\x1b[{lines}A')
        for line_no in range(lines):
            stdout.write('\x1b[2K')
            if line_no == 0:
                stdout.write(prompt + '\n')
            elif line_no <= len(choices):
                option = choices[line_no - 1]
                prefix = '> ' if (line_no - 1) == idx else '  '
                stdout.write(f'{prefix}{option}\n')
            else:
                stdout.write(hint + '\n')
        stdout.flush()
        first = False

    try:
        tty.setraw(fd)
        stdout.write('\x1b[?25l')
        while True:
            render()
            ch = stdin.read(1)
            if ch in ('\n', '\r'):
                stdout.write('\x1b[?25h')
                stdout.write('\n')
                stdout.flush()
                return choices[idx]
            if ch == '\x03':
                raise KeyboardInterrupt
            if ch in ('k', 'K'):
                idx = (idx - 1) % len(choices)
                continue
            if ch in ('j', 'J'):
                idx = (idx + 1) % len(choices)
                continue
            if ch == '\x1b':
                nxt = stdin.read(1)
                if nxt != '[':
                    continue
                arrow = stdin.read(1)
                if arrow == 'A':
                    idx = (idx - 1) % len(choices)
                elif arrow == 'B':
                    idx = (idx + 1) % len(choices)
    finally:
        stdout.write('\x1b[?25h')
        stdout.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
