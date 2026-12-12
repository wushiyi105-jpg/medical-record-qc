"""Typer command line for medical_record_qc."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from medical_record_qc import __version__
from medical_record_qc.domain.analysis import CaseValidationError
from medical_record_qc.domain.engine import (
    ConfirmError,
    build_draft,
    confirm_bundle,
    export_json,
    export_markdown,
    load_case,
    load_review_bundle,
    make_review_bundle,
    run_agent_review,
)
from medical_record_qc.domain.model import (
    ModelCallError,
    ModelConfigError,
    ModelOutputError,
    model_config,
    run_model,
)
from medical_record_qc.domain.plan import PlanError
from medical_record_qc.domain.store import ReviewStore

app = typer.Typer(help="病案质控：病案编码专岗工具(对标 record-coding-evidence)")
console = Console()


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@app.command()
def intake(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
) -> None:
    """Validate a de-identified case and write deterministic hard-fact candidates."""
    try:
        case = load_case(input_path)
        draft = build_draft(case)
    except (CaseValidationError, json.JSONDecodeError, OSError) as exc:
        console.print(f"[red]输入无效：{exc}[/red]")
        raise typer.Exit(2) from exc
    _write_json(out, draft)
    console.print(
        f"[green]facts_ready[/green] out={out} candidates={draft['candidate_count']} "
        f"critical={len(draft['critical_diff_ids'])}"
    )


@app.command()
def review(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
) -> None:
    """Run the configured runtime model and write a review-ready bundle."""
    try:
        case = load_case(input_path)
        draft = build_draft(case)
    except (CaseValidationError, json.JSONDecodeError, OSError) as exc:
        console.print(f"[red]输入无效：{exc}[/red]")
        raise typer.Exit(2) from exc
    try:
        review_output, model_run = run_model(draft)
        bundle = make_review_bundle(case, review_output, model_run)
    except ModelConfigError as exc:
        console.print(f"[red]模型未配置：{exc}[/red]")
        raise typer.Exit(3) from exc
    except (ModelCallError, ModelOutputError) as exc:
        console.print(f"[red]模型调用或输出失败：{exc}[/red]")
        raise typer.Exit(5) from exc
    _write_json(out, bundle)
    console.print(
        f"[green]review_ready[/green] bundle={out} items={len(bundle['review']['items'])} "
        f"model_run={model_run['run_id']}"
    )


@app.command()
def agent(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
) -> None:
    """Run the planning model: query read-only tools first, then draft a revision order."""
    try:
        case = load_case(input_path)
    except (CaseValidationError, json.JSONDecodeError, OSError) as exc:
        console.print(f"[red]输入无效：{exc}[/red]")
        raise typer.Exit(2) from exc
    try:
        bundle = run_agent_review(case)
    except ModelConfigError as exc:
        console.print(f"[red]模型未配置：{exc}[/red]")
        raise typer.Exit(3) from exc
    except ModelCallError as exc:
        console.print(f"[red]模型调用失败：{exc}[/red]")
        raise typer.Exit(5) from exc
    except (PlanError, ModelOutputError) as exc:
        console.print(f"[red]规划或输出门禁失败：{exc}[/red]")
        raise typer.Exit(5) from exc
    _write_json(out, bundle)
    summary = bundle["plan"]["summary"]
    console.print(
        f"[green]review_ready[/green] bundle={out} steps={summary['step_count']} "
        f"tools={summary['tool_calls']} run={bundle['model_run']['run_id']}"
    )


@app.command()
def confirm(
    bundle_path: Annotated[Path, typer.Option("--bundle", "-b", exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)] = Path("review.json"),
) -> None:
    """Recompute hashes and persist the confirmed coding-review artifact."""
    try:
        bundle = load_review_bundle(bundle_path)
        record = confirm_bundle(bundle)
    except (ConfirmError, OSError) as exc:
        console.print(f"[red]确认失败：{exc}[/red]")
        raise typer.Exit(4) from exc
    _write_json(out, record)
    console.print(
        f"[green]confirmed[/green] review_id={record['review_id']};status={record['status']} "
        f"out={out}"
    )


@app.command()
def show(
    review_id: Annotated[str, typer.Option("--review-id", exists=False)],
) -> None:
    """Print a persisted review artifact as JSON."""
    record = ReviewStore().get(review_id)
    if not record:
        console.print(f"[red]未找到正式对象：{review_id}[/red]")
        raise typer.Exit(4)
    console.print_json(json.dumps(record, ensure_ascii=False))


@app.command()
def export(
    review_id: Annotated[str, typer.Option("--review-id", exists=False)],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
    format: Annotated[str, typer.Option("--format", "-f")] = "json",
) -> None:
    """Export a persisted review artifact as JSON or Markdown."""
    record = ReviewStore().get(review_id)
    if not record:
        console.print(f"[red]未找到正式对象：{review_id}[/red]")
        raise typer.Exit(4)
    content = export_markdown(record) if format == "md" else export_json(record)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    console.print(f"[green]exported[/green] format={format} out={out}")


@app.command()
def doctor() -> None:
    """Report package, sample and model configuration availability."""
    sample = Path(__file__).resolve().parents[2] / "examples" / "medical-record-qc-case.json"
    if not sample.exists():
        sample = Path.cwd() / "examples" / "medical-record-qc-case.json"
    console.print(f"package=medical_record_qc version={__version__}")
    console.print(f"sample={'ok' if sample.exists() else 'missing'} path={sample}")
    try:
        config = model_config()
        console.print(f"model=configured provider=openai-compatible model={config['model']}")
    except ModelConfigError as exc:
        console.print(f"model=unconfigured detail={exc}")
    if not sample.exists():
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
