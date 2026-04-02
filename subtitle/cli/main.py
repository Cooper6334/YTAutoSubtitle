import sys
import click
from dotenv import load_dotenv

load_dotenv()

# Ensure UTF-8 output on Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout.reconfigure(encoding="utf-8")
if sys.stderr.encoding and sys.stderr.encoding.lower() not in ("utf-8", "utf8"):
    sys.stderr.reconfigure(encoding="utf-8")


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """Subtitle tool: transcribe, translate, QC, proofread, and embed subtitles.

    Japanese workflow:

    \b
    1. subtitle transcribe video.mp4 -o japanese.srt
    2. subtitle translate japanese.srt -o chinese.srt
    3. subtitle qc japanese.srt chinese.srt
    4. (manually fix chinese.srt)
    5. subtitle embed video.mp4 chinese.srt -o output.mkv

    Chinese transcription + proofread workflow:

    \b
    1. subtitle transcribe video.mp4 --language zh -o chinese.srt
    2. subtitle proofread chinese.srt
    3. (review chinese.srt.proofread.json and apply fixes)
    4. subtitle embed video.mp4 chinese.srt -o output.mkv
    """


from .download import download
from .transcribe import transcribe
from .translate import translate
from .qc import qc
from .embed import embed
from .proofread import proofread

cli.add_command(download)
cli.add_command(transcribe)
cli.add_command(translate)
cli.add_command(qc)
cli.add_command(embed)
cli.add_command(proofread)


if __name__ == "__main__":
    cli()
