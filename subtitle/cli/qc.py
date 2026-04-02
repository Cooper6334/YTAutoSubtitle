import click
from rich.console import Console
from rich.table import Table

console = Console()

CATEGORY_COLORS = {
    "MISTRANSLATION": "red",
    "SIMPLIFIED_CHINESE": "yellow",
    "INCONSISTENCY": "magenta",
    "UNNATURAL": "cyan",
    "UNTRANSLATED": "bright_red",
    "FORMATTING": "blue",
}


@click.command("qc")
@click.argument("source_srt", type=click.Path(exists=True))
@click.argument("translated_srt", type=click.Path(exists=True))
@click.option("-o", "--output", default=None, help="JSON report path (default: <translated>.qc.json)")
@click.option("--model", default=None, help="Claude model override")
def qc(source_srt, translated_srt, output, model):
    """Check translation quality using Claude.

    SOURCE_SRT is the original Japanese SRT.
    TRANSLATED_SRT is the Traditional Chinese SRT to check.
    """
    from ..core.quality_checker import check_quality

    console.print(f"[bold]Quality checking:[/bold] {translated_srt}")

    try:
        report = check_quality(
            source_srt=source_srt,
            translated_srt=translated_srt,
            output_report=output,
            model=model,
        )
    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        raise SystemExit(1)

    summary = report["summary"]
    issues = report["issues"]

    if not issues:
        console.print("[green]No issues found.[/green]")
        return

    console.print(f"\n[bold]Found {summary['total_issues']} issue(s):[/bold]")

    # Summary by category
    for cat, count in summary["by_category"].items():
        color = CATEGORY_COLORS.get(cat, "white")
        console.print(f"  [{color}]{cat}[/{color}]: {count}")

    console.print()

    # Detailed table
    table = Table(show_header=True, header_style="bold", box=None)
    table.add_column("#", style="dim", width=5)
    table.add_column("Timestamp", width=29)
    table.add_column("Category", width=18)
    table.add_column("Issue", width=50)
    table.add_column("Suggestion", width=30)

    for issue in issues:
        cat = issue.get("category", "")
        color = CATEGORY_COLORS.get(cat, "white")
        table.add_row(
            str(issue.get("index", "")),
            issue.get("timestamp", ""),
            f"[{color}]{cat}[/{color}]",
            issue.get("explanation", ""),
            issue.get("suggestion", ""),
        )

    console.print(table)

    report_path = output or translated_srt.replace(".srt", ".qc.json")
    console.print(f"\n[dim]Full report saved to: {report_path}[/dim]")
