import click
from rich.console import Console

console = Console()


@click.command("embed")
@click.argument("video", type=click.Path(exists=True))
@click.argument("srt_file", type=click.Path(exists=True))
@click.option("-o", "--output", required=True, help="Output video path")
@click.option(
    "--mode",
    type=click.Choice(["hard", "soft"]),
    default="soft",
    show_default=True,
    help="hard: burn subtitles in. soft: mux as subtitle stream (MKV).",
)
@click.option("--font", default="Noto Sans TC", show_default=True, help="Font for hard subtitles")
@click.option("--font-size", default=24, show_default=True, type=int)
@click.option("--language", default="zho", show_default=True, help="Subtitle language code (ISO 639-2)")
def embed(video, srt_file, output, mode, font, font_size, language):
    """Embed subtitles into video using FFmpeg.

    VIDEO is the input video file.
    SRT_FILE is the subtitle file to embed.

    Use --mode hard to burn subtitles into frames (no player config needed).
    Use --mode soft to add as a selectable subtitle track (default, MKV output).
    """
    from ..core.embedder import hardcode_subtitles, softcode_subtitles

    console.print(f"[bold]Embedding subtitles:[/bold] {srt_file} → {video}")
    console.print(f"  Mode: {mode}  Output: {output}")

    try:
        if mode == "hard":
            hardcode_subtitles(
                video_path=video,
                srt_path=srt_file,
                output_path=output,
                font_name=font,
                font_size=font_size,
            )
        else:
            softcode_subtitles(
                video_path=video,
                srt_path=srt_file,
                output_path=output,
                subtitle_language=language,
            )
        console.print(f"[green]Done.[/green] Output: {output}")
    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        raise SystemExit(1)
