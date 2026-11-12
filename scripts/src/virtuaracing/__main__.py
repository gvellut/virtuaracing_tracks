from pathlib import Path

import click

from .audio import export_audio
from .collision import read_collision
from .glb import make_glb, make_model_glb
from .markings import bake_track_markings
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
@click.option(
    "--bake-markings",
    is_flag=True,
    help="Bake road paint, tire marks, and coplanar lettering as vertex colors.",
)
def extract(
    rom: Path, output_dir: Path, embed_collision: bool, bake_markings: bool
) -> None:
    """Export all three static circuits and their race-start cameras."""
    try:
        data = load_rom(rom)
        models = []
        for track in TRACKS:
            faces = read_faces(data, track, lift_markings=not bake_markings)
            marking_count = 0
            if bake_markings:
                faces, marking_count = bake_track_markings(track, faces)
            model = make_glb(
                track,
                faces,
                read_collision(data, track) if embed_collision else None,
                float_positions=bake_markings,
            )
            models.append((track, model, marking_count))
        output_dir.mkdir(parents=True, exist_ok=True)
        for track, model, marking_count in models:
            path = output_dir / f"{track.name}.glb"
            path.write_bytes(model)
            baked_summary = (
                f", {marking_count:,} markings baked" if bake_markings else ""
            )
            click.echo(f"{path} ({len(model):,} bytes{baked_summary})")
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
    "--loop-seconds",
    type=click.IntRange(1, 300),
    default=60,
    show_default=True,
    help="WAV duration for looping music.",
)
def extract_audio(rom: Path, output_dir: Path, loop_seconds: int) -> None:
    """Decode music and sound effects from the ROM into PCM WAV files."""
    try:
        data = load_rom(rom)
        music, effects = export_audio(data, output_dir, loop_seconds)
        click.echo(
            f"Exported {music} music cues and {effects} effects to {output_dir}."
        )
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error


cli.add_command(extract_models)
cli.add_command(extract_audio)

if __name__ == "__main__":
    cli()
