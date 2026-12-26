"""The identifier of a page: a pure function of its address."""

from __future__ import annotations

import hashlib

import urls


def doc_id(document_url: str) -> str:
    """'D-' and the first 10 hex digits of the SHA-256 of a document URL.

    Only a value that urls.doc_url leaves unchanged is accepted, so one document never gets two IDs.
    """
    if not isinstance(document_url, str) or not document_url:
        raise ValueError("document URL expected")
    if urls.doc_url(document_url) != document_url:
        raise ValueError("not a document URL")
    return "D-" + hashlib.sha256(document_url.encode("utf-8")).hexdigest()[:10]
