"""
consumer_medical_ai/ai/llm_service.py
LLM calls via Ollama REST API (CPU-only).

All calls go through _call_ollama() which uses httpx with an explicit
timeout so slow/unavailable Ollama never blocks a background thread forever.
"""
from __future__ import annotations
import json
import logging
import os
import re
import textwrap
from datetime import date
from typing import Optional

logger = logging.getLogger(__name__)

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

# Lazy singletons for RAG
_chroma_client = None
_embedding_fn  = None
_collection    = None

# Timeout for ALL Ollama calls (seconds).
# CPU inference is slow; 300s = 5 minutes is generous but bounded.
LLM_TIMEOUT = 300


def _call_ollama(
    prompt: str,
    system: str = "",
    max_tokens: int = 0,
    fmt: str = "",          # pass "json" to enable JSON mode
) -> str:
    """
    Call the locally-running Ollama /api/chat endpoint via httpx.
    Uses an explicit timeout so the background pipeline never hangs forever.
    Returns the model's text response, or an error string on failure.
    """
    from ..core.settings import get_settings
    import httpx

    s = get_settings()
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    body: dict = {
        "model":    s.llm_model,
        "messages": messages,
        "stream":   False,
        "options": {
            "temperature":  0.1,
            "num_predict":  max_tokens or s.llm_max_tokens,
            "num_gpu":      0,
            "num_thread":   s.ollama_num_thread,
        },
    }
    if fmt:
        body["format"] = fmt

    try:
        r = httpx.post(
            f"{s.ollama_base_url}/api/chat",
            json=body,
            timeout=LLM_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
        return data["message"]["content"].strip()
    except httpx.TimeoutException:
        logger.error(f"Ollama timed out after {LLM_TIMEOUT}s")
        return f"[LLM TIMEOUT after {LLM_TIMEOUT}s — Ollama may be overloaded or the model is too large for this CPU]"
    except httpx.ConnectError:
        logger.error("Ollama not reachable")
        return "[LLM UNAVAILABLE — Ollama is not running. Start it with: ollama serve]"
    except Exception as e:
        logger.error(f"Ollama call failed: {e}")
        return f"[LLM ERROR: {e}]"


# ── RAG (vector store) ────────────────────────────────────────────────────
def _get_chroma_collection():
    global _chroma_client, _embedding_fn, _collection
    if _collection is not None:
        return _collection
    try:
        from ..core.settings import get_settings
        import chromadb
        from chromadb.utils import embedding_functions
        s = get_settings()
        _chroma_client = chromadb.PersistentClient(path=str(s.chroma_dir))
        _embedding_fn  = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name="all-MiniLM-L6-v2", device="cpu"
        )
        _collection = _chroma_client.get_or_create_collection(
            name="policy_documents",
            embedding_function=_embedding_fn,
            metadata={"hnsw:space": "cosine"},
        )
        return _collection
    except Exception as e:
        logger.debug(f"Chroma/RAG not available (optional feature): {e}")
        return None


def index_policy_document(text: str, doc_id: str, metadata: dict | None = None) -> None:
    collection = _get_chroma_collection()
    if not collection:
        return
    chunks, size, overlap = [], 500, 50
    start = 0
    while start < len(text):
        chunks.append(text[start:min(start + size, len(text))])
        start += size - overlap
    ids   = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]
    metas = [{**(metadata or {}), "doc_id": doc_id, "chunk": i} for i in range(len(chunks))]
    collection.add(documents=chunks, ids=ids, metadatas=metas)


def retrieve_policy_context(query: str, n_results: int = 5) -> str:
    try:
        collection = _get_chroma_collection()
        if not collection or collection.count() == 0:
            return ""
        results = collection.query(
            query_texts=[query],
            n_results=min(n_results, collection.count())
        )
        return "\n\n---\n\n".join(results.get("documents", [[]])[0])
    except Exception as e:
        logger.warning(f"RAG retrieval failed: {e}")
        return ""


# ── Bill field extraction (used by ocr_service) ───────────────────────────
_EXTRACTION_SYSTEM = (
    "You are a medical billing data extraction engine. "
    "Return ONLY valid JSON matching the schema given. No markdown, no explanation."
)

_EXTRACTION_SCHEMA = """{
  "provider_name": "string",
  "bill_date": "string (MM/DD/YYYY or as found)",
  "npi": "string (10-digit or empty)",
  "total_charged": number,
  "total_covered": number,
  "patient_owed": number,
  "cpt_codes": ["5-digit strings"],
  "hcpcs_codes": ["letter+4digit strings"],
  "icd10_codes": ["diagnosis code strings"],
  "line_items": [
    {"cpt_code": "string", "description": "string", "charged_amount": number, "quantity": 1}
  ]
}"""


def extract_bill_fields(raw_text: str) -> dict | None:
    """
    Use the LLM to extract structured fields from OCR text.
    Returns a dict on success, None on failure/timeout.
    Uses a shorter timeout since this runs before the main analysis.
    """
    global LLM_TIMEOUT
    # Use half the normal timeout for extraction; fail fast to regex fallback
    old_timeout = LLM_TIMEOUT
    LLM_TIMEOUT = 120

    text_sample = raw_text[:3000]
    if len(raw_text) > 3000:
        text_sample += "\n\n[...]\n\n" + raw_text[-500:]

    prompt = (
        f"Extract structured fields from this medical bill and return JSON matching this schema:\n"
        f"{_EXTRACTION_SCHEMA}\n\n"
        f"Rules: extract ALL line items; dollar amounts as numbers; "
        f"provider_name is the facility not the patient.\n\n"
        f"BILL TEXT:\n{text_sample}"
    )

    try:
        content = _call_ollama(prompt, system=_EXTRACTION_SYSTEM, max_tokens=1200, fmt="json")
        LLM_TIMEOUT = old_timeout

        if content.startswith("[LLM"):
            logger.warning(f"LLM extraction returned error: {content[:80]}")
            return None

        # Strip markdown fences just in case
        content = re.sub(r"^```(?:json)?\s*", "", content.strip())
        content = re.sub(r"\s*```$", "", content)

        parsed = json.loads(content)
        logger.info(f"LLM field extraction: {len(parsed.get('line_items', []))} line items, "
                    f"provider='{parsed.get('provider_name','')}', "
                    f"total={parsed.get('total_charged',0)}")
        return parsed
    except json.JSONDecodeError as e:
        logger.warning(f"LLM returned invalid JSON: {e}")
        return None
    except Exception as e:
        logger.warning(f"LLM extraction failed: {e}")
        return None
    finally:
        LLM_TIMEOUT = old_timeout


# ── Bill analysis explanation ─────────────────────────────────────────────
SYSTEM_PROMPT = textwrap.dedent("""
    You are an expert medical billing advocate helping patients understand
    and dispute medical bills. Be concise — this runs on CPU hardware.
    Use plain English. Do not invent facts not in the prompt.
""").strip()


def analyze_bill_with_llm(
    raw_text:        str,
    extracted_data:  dict,
    anomaly_summary: str,
) -> str:
    policy_ctx = retrieve_policy_context(
        f"medical billing {' '.join(extracted_data.get('cpt_codes', [])[:5])}"
    )
    cpt_list = ", ".join(extracted_data.get("cpt_codes", [])[:10]) or "not identified"

    prompt = textwrap.dedent(f"""
        Explain this medical bill in plain English (3-4 short paragraphs):

        Provider: {extracted_data.get('provider_name','Unknown')}
        Date: {extracted_data.get('bill_date','Unknown')}
        Total Charged: ${extracted_data.get('total_charged',0):,.2f}
        Patient Owes: ${extracted_data.get('patient_owed',0):,.2f}
        CPT Codes: {cpt_list}

        Issues found:
        {anomaly_summary or 'None detected.'}

        {('Policy context: ' + policy_ctx[:400]) if policy_ctx else ''}

        Cover: (1) what this bill is for, (2) issues found and why they matter,
        (3) what the patient should do next, (4) estimated potential savings.
        Be brief — 3 to 4 short paragraphs max.
    """).strip()

    result = _call_ollama(prompt, system=SYSTEM_PROMPT, max_tokens=600)
    # If LLM failed/timed out, return the anomaly summary as a fallback
    if result.startswith("[LLM"):
        logger.warning("LLM analysis unavailable, using anomaly summary as fallback")
        return anomaly_summary or "Automated analysis complete. See anomaly details above."
    return result


# ── Appeal letter generation ──────────────────────────────────────────────
def generate_appeal_letter(
    patient_name:      str,
    provider_name:     str,
    bill_date:         str,
    total_charged:     float,
    anomaly_summaries: list[str],
    policy_context:    str = "",
    letter_type:       str = "insurance_appeal",
) -> str:
    anomalies_block = "\n".join(f"  - {s}" for s in anomaly_summaries) or "  - General billing concerns"

    instructions = {
        "no_surprises_act":  "Write a formal dispute letter invoking the No Surprises Act (42 U.S.C. sec 300gg-111). Reference the patient's right to IDR.",
        "provider_dispute":  "Write a formal billing dispute to the provider's billing dept. Request itemised bill and correction to Medicare/benchmark rates.",
        "insurance_appeal":  "Write a formal insurance appeal to the Appeals Department. Dispute errors and invoke patient rights under plan documents.",
    }
    instruction = instructions.get(letter_type, instructions["insurance_appeal"])

    prompt = textwrap.dedent(f"""
        {instruction}

        PATIENT: {patient_name}
        PROVIDER: {provider_name}
        BILL DATE: {bill_date}
        TOTAL CHARGED: ${total_charged:,.2f}
        DATE: {date.today().strftime("%B %d, %Y")}

        BILLING ISSUES:
        {anomalies_block}
        {('\\nPOLICY CONTEXT:\\n' + policy_context[:400]) if policy_context else ''}

        Write the complete formal letter with: salutation, each billing error with CPT codes,
        Medicare rate references, legal basis, specific demand, closing requesting written
        response within 30 days, and signature block for {patient_name}.
        Keep it professional and concise.
    """).strip()

    result = _call_ollama(prompt, system=SYSTEM_PROMPT, max_tokens=1000)
    if result.startswith("[LLM"):
        # Return a basic template if LLM is unavailable
        return _fallback_letter(patient_name, provider_name, bill_date,
                                total_charged, anomaly_summaries, letter_type)
    return result


def _fallback_letter(patient_name, provider_name, bill_date,
                     total_charged, anomaly_summaries, letter_type) -> str:
    """Basic template used when Ollama is unavailable."""
    issues = "\n".join(f"  • {s}" for s in anomaly_summaries) or "  • Billing discrepancies identified"
    return textwrap.dedent(f"""
        {date.today().strftime("%B %d, %Y")}

        Re: Billing Dispute — {provider_name} — Date of Service: {bill_date}
        Patient: {patient_name} | Total Billed: ${total_charged:,.2f}

        To Whom It May Concern,

        I am writing to formally dispute the charges on the above-referenced medical bill.
        My automated billing analysis has identified the following concerns:

        {issues}

        I request a detailed itemised statement and correction of any charges that exceed
        Medicare or benchmark rates. Please respond in writing within 30 days.

        Sincerely,
        {patient_name}
    """).strip()
