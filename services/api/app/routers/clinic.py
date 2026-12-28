"""Clinic setup: upload the list of doctors, look at what was understood, confirm."""

from __future__ import annotations

import asyncio

from anshin_core.models import ClinicNow, ClinicPreview, ClinicSetup
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..clinic_setup import BadSetup, clinic_now, use_clinic, use_demo_hospital
from ..clinic_sheet import MAX_BYTES, SheetError, example_sheet, read_sheet
from ..db.session import get_session

router = APIRouter(prefix="/api/clinic", tags=["clinic setup"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class StaffBody(BaseModel):
    staff: str = Field("front-desk-1", max_length=80)


@router.get("")
async def now(db: AsyncSession = Depends(get_session)) -> ClinicNow:
    """Who Anshin works for now, and the doctors it offers."""
    return await clinic_now(db)


@router.get("/example.xlsx")
async def example() -> Response:
    """A sheet to fill in."""
    headers = {"Content-Disposition": 'attachment; filename="anshin-doctors-example.xlsx"'}
    return Response(example_sheet(), media_type=XLSX, headers=headers)


@router.post("/preview")
async def preview(request: Request, filename: str = "") -> ClinicPreview:
    """The body is the file itself (.xlsx or .csv, up to 1 MB). Nothing is saved."""
    data = b""
    async for part in request.stream():
        data += part
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "The file is larger than 1 MB.")
    try:
        return await asyncio.to_thread(read_sheet, data, filename)
    except SheetError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("")
async def confirm(body: ClinicSetup, db: AsyncSession = Depends(get_session)) -> ClinicNow:
    """A person has looked at the preview: Anshin now offers these doctors, and no others."""
    try:
        return await use_clinic(db, body)
    except BadSetup as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/reset")
async def reset(body: StaffBody, db: AsyncSession = Depends(get_session)) -> ClinicNow:
    """Back to the demo hospital and its doctors. Visits already booked stay."""
    return await use_demo_hospital(db, body.staff)
