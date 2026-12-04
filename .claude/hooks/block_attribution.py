#!/usr/bin/env python3
"""PreToolUse hook: refuse shell commands that would publish assistant attribution.

It reads the hook payload from stdin and inspects Bash commands that create
commits or write to GitHub (``git commit``, ``gh``, ``curl`` to the GitHub API).
The command text and the files it passes as ``@file`` or ``--input file`` are
searched for attribution lines. Exit code 2 blocks the command and returns the
message on stderr; any other command passes untouched.
"""
import json
import os
import re
import shlex
import sys

ATTRIBUTION = re.compile(
    r'co-authored-by:.*(claude|anthropic)'
    r'|generated (with|by).{0,40}claude'
    r'|claude-session:'
    r'|claude\.ai/code'
    r'|claude\.com/claude-code'
    r'|noreply@anthropic\.com',
    re.IGNORECASE)

PUBLISHING = re.compile(r'\bgit\b[^|;&]*\bcommit\b|\bgh\s|api\.github\.com')

MAX_FILE_SIZE = 1024 * 1024


def referenced_files(command, cwd):
    """Paths the command reads its message or request body from."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    paths = []
    for position, token in enumerate(tokens):
        if token in ('--input', '--body-file', '-F', '--file') and position + 1 < len(tokens):
            paths.append(tokens[position + 1])
        if '@' in token:
            paths.append(token.split('@', 1)[1])
    for path in paths:
        full_path = os.path.join(cwd, os.path.expanduser(path))
        if os.path.isfile(full_path) and os.path.getsize(full_path) <= MAX_FILE_SIZE:
            yield full_path


def find_attribution(command, cwd):
    match = ATTRIBUTION.search(command)
    if match:
        return match.group(0), 'the command'
    for path in referenced_files(command, cwd):
        try:
            with open(path, encoding='utf-8', errors='replace') as source:
                match = ATTRIBUTION.search(source.read())
        except OSError:
            continue
        if match:
            return match.group(0), path
    return None, None


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if payload.get('tool_name') != 'Bash':
        return 0
    command = (payload.get('tool_input') or {}).get('command') or ''
    if not PUBLISHING.search(command):
        return 0
    found, where = find_attribution(command, payload.get('cwd') or os.getcwd())
    if not found:
        return 0
    sys.stderr.write(
        "Blocked: assistant attribution (%r) found in %s. This repository does not "
        "allow it in commits, pull requests, reviews or comments (CLAUDE.md, "
        "'No LLM References'). Remove it and run the command again.\n" % (found, where))
    return 2


if __name__ == '__main__':
    sys.exit(main())
