"""Normalize a plain domain list into AGH bracket format entries.

This script reads an input file line-by-line and converts plain domain
lines (or lines prefixed with `full:`) into the AGH bracket format:

    [/domain/]<DNS>

Lines that already look like AGH entries, lines beginning with protocols
(`udp://`, `tls://`, etc.), IP address lines, or comments (`#`) are left
unchanged.

The script supports safe writing: backups, atomic replace, dry-run and
verbose output.
"""

import argparse
import os
import re
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path


IP_PATTERN = re.compile(r'^(\d{1,3}\.){3}\d{1,3}(:\d+)?$')
PROTOCOL_PREFIXES = ('udp://', 'tcp://', 'tls://', 'https://', 'h3://', 'quic://', 'sdns://')


@dataclass(frozen=True)
class ProcessingOptions:
    """Options for converting a domain list."""

    input_path: Path
    dns: str
    output_path: Path | None = None
    backup: bool = True
    dry_run: bool = False
    verbose: bool = False


def _is_preserved_line(line: str) -> bool:
    """Return whether a line already uses a format that should be preserved."""
    return (
        line.startswith('[')
        or line.startswith(PROTOCOL_PREFIXES)
        or IP_PATTERN.match(line) is not None
    )


def _transform_line(line: str, dns: str, verbose: bool) -> str | None:
    """Convert one plain domain to AGH format or preserve/skip the line."""
    stripped = line.strip()
    if not stripped:
        return None
    if stripped.startswith('regexp:'):
        if verbose:
            print(f"Skipping regexp line: {stripped}")
        return None
    if stripped.startswith('#') or _is_preserved_line(stripped):
        return line

    domain = stripped
    if domain.startswith('full:') and len(domain) > len('full:'):
        domain = domain[len('full:'):].strip()
    return f'[/{domain}/]{dns}'


def _transform_lines(lines: list[str], dns: str, verbose: bool) -> list[str]:
    """Convert an input list while preserving supported existing entries."""
    transformed = []
    for line in lines:
        converted = _transform_line(line, dns, verbose)
        if converted is not None:
            transformed.append(converted)
    return transformed


def _write_atomically(output_path: Path, content: str) -> None:
    """Write content via a temporary file in the output directory."""
    file_descriptor, temporary_path = tempfile.mkstemp(dir=output_path.parent)
    try:
        with os.fdopen(file_descriptor, 'w', encoding='utf-8') as output_file:
            output_file.write(content)

        if output_path.exists():
            file_mode = stat.S_IMODE(output_path.stat().st_mode)
            os.chmod(temporary_path, file_mode)

        os.replace(temporary_path, output_path)
    finally:
        Path(temporary_path).unlink(missing_ok=True)


def process_file(options: ProcessingOptions) -> int:
    """Read, transform, and write a domain list according to the given options."""
    input_path = options.input_path
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    lines = _transform_lines(
        input_path.read_text(encoding='utf-8').splitlines(),
        options.dns,
        options.verbose,
    )
    output_path = options.output_path or input_path

    if options.dry_run:
        added = sum(line.startswith('[/') for line in lines)
        print(
            f"Dry run: would write {len(lines)} lines to {output_path} "
            f"(added {added} bracketed entries)"
        )
        return 0

    if (
        options.backup
        and output_path.exists()
        and output_path.resolve() == input_path.resolve()
    ):
        backup_path = input_path.with_suffix(f'{input_path.suffix}.bak')
        shutil.copy2(input_path, backup_path)
        if options.verbose:
            print(f'Backup created at: {backup_path}')

    _write_atomically(output_path, '\n'.join(lines) + '\n')
    if options.verbose:
        print(f'Wrote {len(lines)} lines to {output_path}')
    else:
        print(f'Processed {input_path} -> {output_path} (lines: {len(lines)})')

    return len(lines)


def validate_dns(dns: str) -> bool:
    """Return whether a DNS target contains a non-whitespace value."""
    # very relaxed validation: allow scheme://..., or ip:port, or bare ip
    return bool(dns and dns.strip())


def main():
    """Parse command-line arguments and run the conversion."""
    parser = argparse.ArgumentParser(description='Convert domain list to AGH bracket format')
    parser.add_argument('input_file', help='Input file to process')
    parser.add_argument(
        '--dns',
        required=True,
        help='DNS string to append (e.g. tls://223.5.5.5 or 127.0.0.1:54)',
    )
    parser.add_argument(
        '--output',
        '-o',
        help='Write to this file instead of overwriting input',
    )
    parser.add_argument(
        '--no-backup',
        dest='backup',
        action='store_false',
        help='Do not create a .bak backup when overwriting',
    )
    parser.add_argument('--dry-run', action='store_true', help='Show changes but do not write')
    parser.add_argument('--verbose', '-v', action='store_true', help='Verbose logging')

    args = parser.parse_args()

    if not validate_dns(args.dns):
        parser.error('Invalid --dns argument')

    try:
        process_file(
            ProcessingOptions(
                input_path=Path(args.input_file),
                dns=args.dns,
                output_path=Path(args.output) if args.output else None,
                backup=args.backup,
                dry_run=args.dry_run,
                verbose=args.verbose,
            )
        )
    except (OSError, UnicodeError) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
