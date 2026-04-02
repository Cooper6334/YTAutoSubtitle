import click
from rich.console import Console

console = Console()


@click.command("translate")
@click.argument("srt_file", type=click.Path(exists=True))
@click.option("-o", "--output", default=None, help="Output SRT path (default: <input>.zh.srt)")
@click.option("--model", default=None, help="Claude model override")
def translate(srt_file, output, model):
    """Translate a Japanese SRT file to Traditional Chinese using Claude.

    SRT_FILE is the Japanese SRT file to translate.
    """
    from ..core.translator import translate_srt

    console.print(f"[bold]Translating:[/bold] {srt_file}")

    try:
        result = translate_srt(
            input_srt=srt_file,
            output_srt=output,
            model=model,
        )
        console.print(f"[green]Done.[/green] Translated SRT: {result}")
    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        raise SystemExit(1)
