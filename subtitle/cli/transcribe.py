import os
import click
from rich.console import Console

console = Console()


@click.command("transcribe")
@click.argument("audio", type=click.Path(exists=True))
@click.option("-o", "--output", default=None, help="Output SRT path (default: <input>.srt)")
@click.option(
    "--backend",
    type=click.Choice(["local", "openai-api"]),
    default="local",
    show_default=True,
    help="Whisper backend",
)
@click.option("--model", default="large-v3", show_default=True, help="Whisper model name")
@click.option("--language", default="ja", show_default=True)
@click.option(
    "--initial-prompt",
    default=None,
    help="Prompt to guide Whisper (default: auto-selected by --language)",
)
@click.option(
    "--device",
    type=click.Choice(["auto", "cpu", "cuda"]),
    default="auto",
    show_default=True,
)
@click.option("--api-key", envvar="OPENAI_API_KEY", help="OpenAI API key (for openai-api backend)")
def transcribe(audio, output, backend, model, language, initial_prompt, device, api_key):
    """Convert audio/video to SRT subtitles using Whisper.

    AUDIO can be any format supported by ffmpeg (mp4, mkv, mp3, wav, etc.).
    """
    from ..core.transcriber import transcribe as _transcribe

    console.print(f"[bold]Transcribing:[/bold] {audio}")
    console.print(f"  Backend: {backend}  Model: {model}  Language: {language}")

    try:
        result = _transcribe(
            audio_path=audio,
            output_srt=output,
            backend=backend,
            model=model,
            language=language,
            initial_prompt=initial_prompt,
            device=device,
            api_key=api_key,
        )
        console.print(f"[green]Done.[/green] SRT saved to: {result}")
    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        raise SystemExit(1)
