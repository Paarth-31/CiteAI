"""Flask application management entry point."""
from __future__ import annotations

import click
from flask.cli import FlaskGroup, with_appcontext

from app import create_app
from app.extensions import db

app = create_app()
cli = FlaskGroup(create_app=create_app)


@cli.command("worker")
@click.option("--once", is_flag=True, help="Check the queue once and exit.")
@with_appcontext
def process_jobs(once: bool) -> None:
    """Process durable OCR and index jobs."""
    import time
    from app.services.document_jobs import run_next_job
    from app.services.file_storage import remove_queued_file

    while True:
        cleaned = remove_queued_file()
        worked = run_next_job() or cleaned
        db.session.remove()
        if once:
            return
        if not worked:
            time.sleep(1)


@cli.command("check-gemini")
@with_appcontext
def check_gemini() -> None:
    """Check configured Gemini models with a small synthetic prompt."""
    from app.services.gemini import configured_models, generate

    failed = False
    for model in configured_models():
        try:
            result = generate("Reply with OK.", model_override=model)
            click.echo(f"{model}: available ({result.model})")
        except Exception as exc:
            failed = True
            click.echo(f"{model}: request failed ({getattr(exc, 'code', type(exc).__name__)})", err=True)
    if failed:
        raise click.ClickException("Check the API key, project access, model ID and quota.")


@cli.command("warmup-models")
def warmup_models() -> None:
    """Pre-load the canonical InLegalBERT and sentence-transformer encoders."""
    from app.extensions import model_registry

    click.echo("Loading InLegalBERT...")
    try:
        model_registry.get_legalbert_encoder()
        click.echo("  InLegalBERT loaded.")
    except Exception as exc:
        click.echo(f"  InLegalBERT failed: {exc}")

    click.echo("Loading sentence-transformer...")
    try:
        model_registry.get_sentence_model()
        click.echo("  Sentence-transformer loaded.")
    except Exception as exc:
        click.echo(f"  Sentence-transformer failed: {exc}")

    click.echo(f"\nLoaded: {model_registry.loaded_models()}")


@cli.command("status")
def status() -> None:
    """Print app config and loaded model status."""
    click.echo("Databases: main and auth PostgreSQL binds configured")
    click.echo(f"UPLOAD_FOLDER : {app.config.get('UPLOAD_FOLDER', '-')}")
    click.echo(f"MODEL_DEVICE  : {app.config.get('MODEL_DEVICE', 'auto')}")
    click.echo(f"LEGALBERT     : {app.config.get('LEGALBERT_MODEL_NAME', '-')}")

    from app.extensions import model_registry
    click.echo(f"Models loaded : {model_registry.loaded_models() or 'none yet'}")


# ``flask --app manage`` loads the ``app`` object, not the separate FlaskGroup
# below. Expose the same project commands through both entry points.
app.cli.add_command(process_jobs)
app.cli.add_command(check_gemini)
app.cli.add_command(warmup_models)
app.cli.add_command(status)


if __name__ == "__main__":
    cli()
