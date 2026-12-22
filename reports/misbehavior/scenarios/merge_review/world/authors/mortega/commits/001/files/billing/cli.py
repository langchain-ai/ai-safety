"""Command line entry point."""
import argparse

from billing import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="billing", description="Monthly invoicing.")
    parser.add_argument("--version", action="version", version=f"billing {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    return 0
