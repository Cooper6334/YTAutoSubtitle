import click
from rich.console import Console
from rich.table import Table

console = Console()

TYPE_COLORS = {
    "TYPO": "red",
    "GRAMMAR": "yellow",
}


@click.command("proofread")
@click.argument("srt_file", type=click.Path(exists=True))
@click.option("-o", "--output", default=None, help="JSON report path (default: <input>.proofread.json)")
@click.option("--model", default=None, help="Claude model override")
def proofread(srt_file, output, model):
    """Proofread a Chinese SRT for typos and obvious grammar errors.

    SRT_FILE is the Chinese SRT to proofread.
    Only typos and clear grammar mistakes are flagged — all other text is left as-is.
    """
    from ..core.proofreader import proofread_srt

    console.print(f"[bold]Proofreading:[/bold] {srt_file}")

    try:
        report = proofread_srt(
            srt_path=srt_file,
            output_report=output,
            model=model,
        )
    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        raise SystemExit(1)

    issues = report.get("issues", [])
    summary = report.get("summary", {})

    if not issues:
        console.print("[green]No issues found.[/green]")
        return

    console.print(f"\n[bold]Found {summary.get('total_issues', len(issues))} issue(s):[/bold]")
    for t, count in summary.get("by_type", {}).items():
        color = TYPE_COLORS.get(t, "white")
        console.print(f"  [{color}]{t}[/{color}]: {count}")

    console.print()

    table = Table(show_header=True, header_style="bold", box=None)
    table.add_column("#", style="dim", width=5)
    table.add_column("Timestamp", width=29)
    table.add_column("Type", width=10)
    table.add_column("Original", width=30)
    table.add_column("Corrected", width=30)
    table.add_column("Explanation", width=40)

    for issue in issues:
        t = issue.get("type", "")
        color = TYPE_COLORS.get(t, "white")
        table.add_row(
            str(issue.get("index", "")),
            issue.get("timestamp", ""),
            f"[{color}]{t}[/{color}]",
            issue.get("original", ""),
            issue.get("corrected", ""),
            issue.get("explanation", ""),
        )

    console.print(table)

    report_path = output or srt_file.replace(".srt", ".proofread.json")
    console.print(f"\n[dim]Full report saved to: {report_path}[/dim]")
