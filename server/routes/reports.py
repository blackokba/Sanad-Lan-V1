from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session
from ..common import audit, page
from ..database import get_db
from ..security import staff
from ..services.analytics import build_summary, csv_bytes, pdf_bytes

router = APIRouter(dependencies=[Depends(staff)])


@router.get('/reports')
def reports(request: Request, db: Session = Depends(get_db)):
    summary = build_summary(db, request.app.state.settings.today())
    return page(request, 'reports.html', 'التقارير', 'reports', summary=summary)


@router.get('/reports/{extension}')
def export(extension: str, request: Request, db: Session = Depends(get_db)):
    if extension not in ('pdf', 'csv'):
        raise HTTPException(404, 'صيغة غير متاحة.')
    today = request.app.state.settings.today()
    summary = build_summary(db, today)
    if extension == 'pdf':
        content, mime = pdf_bytes(summary, today), 'application/pdf'
    else:
        content, mime = csv_bytes(summary), 'text/csv'
    audit(db, request, 'report.exported', extension)
    db.commit()
    return Response(content, media_type=mime, headers={'Content-Disposition': f'attachment; filename="sanad-{today}.{extension}"'})
