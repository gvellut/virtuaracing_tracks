from pathlib import Path

import click

from .audio import export_audio
from .collision import read_collision
from .glb import make_glb, make_model_glb
from .models import read_models
from .rom import TRACKS, load_rom, read_faces


@click.group()
def cli() -> None:
    """Tools for the European Virtua Racing Mega Drive ROM."""


@click.command()
@click.option(
    "--rom",
    required=True,
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
    help="Path to the unmodified European ROM.",
)
@click.option(
    "--output-dir",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Directory for beginner.glb, medium.glb, and expert.glb.",
)
@click.option(
    "--embed-collision",
    is_flag=True,
    help="Embed the ROM's surface and ground-height grids in each GLB.",
)
def extract(rom: Path, output_dir: Path, embed_collision: bool) -> None:
    """Export all three static circuits and their race-start cameras."""
    try:
        data = load_rom(rom)
        models = [
            (
                track,
                make_glb(
                    track,
                    read_faces(data, track),
                    read_collision(data, track) if embed_collision else None,
                ),
            )
            for track in TRACKS
        ]
        output_dir.mkdir(parents=True, exist_ok=True)
        for track, model in models:
            path = output_dir / f"{track.name}.glb"
            path.write_bytes(model)
            click.echo(f"{path} ({len(model):,} bytes)")
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error


cli.add_command(extract)


@click.command("extract-models")
@click.option(
    "--rom",
    required=True,
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
    help="Path to the unmodified European ROM.",
)
@click.option(
    "--output-dir",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Directory for the standalone GLBs.",
)
def extract_models(rom: Path, output_dir: Path) -> None:
    """Export standalone models, including cars and pit crew poses."""
    try:
        models = read_models(load_rom(rom))
        output_dir.mkdir(parents=True, exist_ok=True)
        for model in models:
            path = output_dir / f"{model.name}.glb"
            path.write_bytes(make_model_glb(model))
        click.echo(f"Exported {len(models)} models to {output_dir}.")
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error


@click.command("extract-audio")
@click.option(
    "--rom",
    required=True,
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
    help="Path to the unmodified European ROM.",
)
@click.option(
    "--output-dir",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Directory for the music and effects folders.",
)
@click.option(
    "--core",
    required=True,
    envvar="PICODRIVE_CORE",
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
    help="Path to the PicoDrive Libretro shared library.",
)
@click.option(
    "--loop-seconds",
    type=click.IntRange(1, 300),
    default=60,
    show_default=True,
    help="Recording duration for looping music.",
)
def extract_audio(rom: Path, output_dir: Path, core: Path, loop_seconds: int) -> None:
    """Export music and sound effects as PCM WAV files."""
    try:
        data = load_rom(rom)
        music, effects = export_audio(data, core, output_dir, loop_seconds)
        click.echo(
            f"Exported {music} music cues and {effects} effects to {output_dir}."
        )
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error


cli.add_command(extract_models)
cli.add_command(extract_audio)

if __name__ == "__main__":
    cli()
