"""
consumer_medical_ai/scripts/cli.py
Command-line tool for testing and running Consumer Medical AI components.

Usage:
  python scripts/cli.py init-db
  python scripts/cli.py test-ocr path/to/bill.pdf
  python scripts/cli.py analyze  path/to/bill.pdf
  python scripts/cli.py letter   path/to/bill.pdf --name "Jane Smith" --type insurance_appeal
  python scripts/cli.py check    (system health check)
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn

console = Console()


def cmd_init_db():
    from consumer_medical_ai.core.database import init_db, SessionLocal
    from consumer_medical_ai.core.auth import create_demo_user
    with console.status("Initialising database…"):
        init_db()
        with SessionLocal() as db:
            create_demo_user(db)
    console.print("[green]✓[/green] Database ready.")


def cmd_check():
    console.print(Panel("Consumer Medical AI — System Check", style="bold blue"))
    checks = []

    # Python packages
    for pkg in ["fastapi", "pytesseract", "sklearn", "chromadb", "ollama", "reportlab"]:
        try:
            __import__(pkg.replace("-", "_"))
            checks.append((pkg, "✓ Installed", "green"))
        except ImportError:
            checks.append((pkg, "✗ Missing", "red"))

    # Tesseract
    try:
        import pytesseract
        ver = pytesseract.get_tesseract_version()
        checks.append(("Tesseract OCR", f"✓ v{ver}", "green"))
    except Exception as e:
        checks.append(("Tesseract OCR", f"✗ {e}", "red"))

    # Ollama
    try:
        import httpx
        r = httpx.get("http://localhost:11434/api/tags", timeout=3)
        checks.append(("Ollama Server", "✓ Running", "green"))
    except Exception:
        checks.append(("Ollama Server", "✗ Not running (run: ollama serve)", "yellow"))

    # DB
    try:
        from consumer_medical_ai.core.database import engine
        with engine.connect() as conn:
            conn.execute(__import__("sqlalchemy").text("SELECT 1"))
        checks.append(("Database", "✓ Connected", "green"))
    except Exception as e:
        checks.append(("Database", f"✗ {e}", "red"))

    tbl = Table(show_header=True, header_style="bold cyan")
    tbl.add_column("Component", style="bold")
    tbl.add_column("Status")
    for name, status, color in checks:
        tbl.add_row(name, f"[{color}]{status}[/{color}]")
    console.print(tbl)


def cmd_test_ocr(file_path: str):
    from consumer_medical_ai.services.ocr_service import process_bill_file
    console.print(f"[cyan]Running OCR on:[/cyan] {file_path}")
    with Progress(SpinnerColumn(), TextColumn("{task.description}"), transient=True) as p:
        task = p.add_task("Extracting text…")
        raw_text, extracted = process_bill_file(file_path)

    console.print(Panel(raw_text[:500] + ("…" if len(raw_text) > 500 else ""),
                        title="Extracted Text (first 500 chars)", style="dim"))

    tbl = Table(title="Structured Fields", show_header=True, header_style="bold")
    tbl.add_column("Field"); tbl.add_column("Value")
    for k, v in extracted.items():
        if k not in ("line_items", "raw_text_length"):
            tbl.add_row(k, str(v)[:80])
    console.print(tbl)

    if extracted.get("line_items"):
        li_tbl = Table(title="Line Items", show_header=True, header_style="bold")
        li_tbl.add_column("CPT"); li_tbl.add_column("Description"); li_tbl.add_column("Charged")
        for li in extracted["line_items"]:
            li_tbl.add_row(li["cpt_code"], li["description"][:50], f"${li['charged_amount']:,.2f}")
        console.print(li_tbl)


def cmd_analyze(file_path: str):
    from consumer_medical_ai.services.ocr_service import process_bill_file
    from consumer_medical_ai.services.anomaly_service import analyze_bill
    from consumer_medical_ai.core.database import SessionLocal, LineItem

    console.print(f"[cyan]Analysing:[/cyan] {file_path}")

    with Progress(SpinnerColumn(), TextColumn("{task.description}"), transient=True) as p:
        p.add_task("OCR extraction…")
        raw_text, extracted = process_bill_file(file_path)

    with SessionLocal() as db:
        # Build temporary LineItem objects (not saved)
        items = []
        for raw in extracted.get("line_items", []):
            li = LineItem(
                bill_id="cli-test",
                cpt_code=raw.get("cpt_code", ""),
                description=raw.get("description", ""),
                charged_amount=raw.get("charged_amount", 0.0),
            )
            items.append(li)

        with Progress(SpinnerColumn(), TextColumn("{task.description}"), transient=True) as p:
            p.add_task("Running anomaly detection…")
            report = analyze_bill(items, extracted.get("total_charged", 0.0), db)

    # Print results
    risk_color = "red" if report.risk_score > .6 else "yellow" if report.risk_score > .3 else "green"
    console.print(Panel(
        f"Risk Score: [{risk_color}]{report.risk_score:.0%}[/{risk_color}]\n"
        f"Anomalies: {len(report.anomalies)}\n"
        f"Potential Savings: [green]${report.potential_savings:,.2f}[/green]\n\n"
        f"{report.summary}",
        title="Analysis Report", style="bold"
    ))

    if report.anomalies:
        tbl = Table(title="Anomalies Detected", show_header=True, header_style="bold red")
        tbl.add_column("Type"); tbl.add_column("CPT"); tbl.add_column("Charged")
        tbl.add_column("Reference"); tbl.add_column("Overage"); tbl.add_column("Conf.")
        for a in report.anomalies:
            tbl.add_row(
                a.anomaly_type.value, a.cpt_code,
                f"${a.charged:,.2f}", f"${a.reference:,.2f}",
                f"{a.overage_pct:.0f}%", f"{a.confidence:.0%}"
            )
        console.print(tbl)


def cmd_letter(file_path: str, patient_name: str, letter_type: str, fmt: str):
    from consumer_medical_ai.services.ocr_service import process_bill_file
    from consumer_medical_ai.services.anomaly_service import analyze_bill
    from consumer_medical_ai.ai.llm_service import generate_appeal_letter
    from consumer_medical_ai.services.letter_service import save_letter
    from consumer_medical_ai.core.database import SessionLocal, LineItem
    from consumer_medical_ai.core.settings import get_settings
    import uuid

    settings = get_settings()
    console.print(f"[cyan]Processing:[/cyan] {file_path}")

    with Progress(SpinnerColumn(), TextColumn("{task.description}")) as p:
        t1 = p.add_task("OCR extraction…")
        raw_text, extracted = process_bill_file(file_path)
        p.update(t1, completed=100)

        t2 = p.add_task("Anomaly detection…")
        with SessionLocal() as db:
            items = [LineItem(bill_id="cli", cpt_code=r.get("cpt_code",""),
                              description=r.get("description",""),
                              charged_amount=r.get("charged_amount",0.0))
                     for r in extracted.get("line_items", [])]
            report = analyze_bill(items, extracted.get("total_charged", 0.0), db)
        p.update(t2, completed=100)

        t3 = p.add_task("Generating letter with LLM…")
        summaries = [f"{a.anomaly_type.value.upper()}: CPT {a.cpt_code} — {a.evidence[:200]}"
                     for a in report.anomalies]
        letter_text = generate_appeal_letter(
            patient_name=patient_name,
            provider_name=extracted.get("provider_name", "Provider"),
            bill_date=extracted.get("bill_date", ""),
            total_charged=extracted.get("total_charged", 0.0),
            anomaly_summaries=summaries,
            letter_type=letter_type,
        )
        p.update(t3, completed=100)

        t4 = p.add_task("Saving letter file…")
        out_path = save_letter(
            letter_text=letter_text,
            bill_id=str(uuid.uuid4()),
            letter_dir=str(settings.letter_dir),
            patient_name=patient_name,
            provider_name=extracted.get("provider_name", ""),
            fmt=fmt,
        )
        p.update(t4, completed=100)

    console.print(f"\n[green]✓[/green] Appeal letter saved to: [bold]{out_path}[/bold]")
    console.print("\n[dim]Letter preview (first 400 chars):[/dim]")
    console.print(Panel(letter_text[:400] + "…", style="dim"))


# ── Argument parsing ────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="Consumer Medical AI — Command Line Interface",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/cli.py init-db
  python scripts/cli.py check
  python scripts/cli.py test-ocr bill.pdf
  python scripts/cli.py analyze  bill.pdf
  python scripts/cli.py letter   bill.pdf --name "Jane Smith"
        """
    )
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("init-db",  help="Initialise database and create demo user")
    sub.add_parser("check",    help="System health check")

    p_ocr = sub.add_parser("test-ocr", help="Test OCR extraction on a file")
    p_ocr.add_argument("file", help="Path to bill file (PDF/image)")

    p_an = sub.add_parser("analyze", help="Full anomaly analysis (no LLM)")
    p_an.add_argument("file", help="Path to bill file")

    p_lt = sub.add_parser("letter", help="Generate an appeal letter")
    p_lt.add_argument("file",         help="Path to bill file")
    p_lt.add_argument("--name",       default="Patient", help="Patient full name")
    p_lt.add_argument("--type",       default="insurance_appeal",
                      choices=["insurance_appeal","provider_dispute","no_surprises_act"])
    p_lt.add_argument("--fmt",        default="pdf", choices=["pdf","docx"])

    args = parser.parse_args()

    if   args.cmd == "init-db":  cmd_init_db()
    elif args.cmd == "check":    cmd_check()
    elif args.cmd == "test-ocr": cmd_test_ocr(args.file)
    elif args.cmd == "analyze":  cmd_analyze(args.file)
    elif args.cmd == "letter":   cmd_letter(args.file, args.name, args.type, args.fmt)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
