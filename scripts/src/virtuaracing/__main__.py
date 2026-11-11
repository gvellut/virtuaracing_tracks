from pathlib import Path

import click

from .collision import read_collision
from .glb import make_glb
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

if __name__ == "__main__":
    cli()
