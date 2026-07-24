from fastapi import FastAPI, Depends, HTTPException, UploadFile, File
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
import visitor_models  
from datetime import datetime, timezone, timedelta
from typing import Optional, List
import secrets
import csv
import io

# ---------------------------------------------------------
# DATABASE CONNECTION SETUP
# ---------------------------------------------------------
SQLALCHEMY_DATABASE_URL = "sqlite:///school_erp.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

visitor_models.Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

app = FastAPI(title="SGS Campus ERP API - Phase 3")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], 
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------
# DATA SCHEMAS
# ---------------------------------------------------------
class VisitorRegisterRequest(BaseModel):
    full_name: str
    phone_number: str
    visitor_type: str

class SiteAccessCreate(BaseModel):
    full_name: str
    phone_number: str
    visitor_type: str
    pass_number: str
    host_department: str
    purpose_of_visit: str

class QRScanActionRequest(BaseModel):
    token: str
    routing_action: str # "Zone Access" or "Office / Reception"

class CheckInRequest(BaseModel):
    host_department: str
    purpose_of_visit: str
    pass_number: str
class WorkerCheckInRequest(BaseModel):
    visitor_id: int
    tag_number: str

class AdHocWorkerRequest(BaseModel):
    full_name: str
    phone_number: str
    purpose: str
    tag_number: str
# ---------------------------------------------------------
# ENDPOINTS
# ---------------------------------------------------------
@app.get("/api/workers/roster")
def get_worker_roster(db: Session = Depends(get_db)):
    """Gets all pre-registered laborers."""
    workers = db.query(visitor_models.VisitorProfile).filter(
        visitor_models.VisitorProfile.visitor_type == "Worker"
    ).all()
    return {"status": "Success", "workers": [{"id": w.id, "name": w.full_name, "phone": w.phone_number} for w in workers]}

@app.post("/api/workers/check-in")
def worker_quick_check_in(req: WorkerCheckInRequest, db: Session = Depends(get_db)):
    """Checks in a pre-registered worker."""
    new_log = visitor_models.VisitLog(
        visitor_id=req.visitor_id,
        host_department="Maintenance",
        purpose_of_visit="Daily Labor",
        pass_number=req.tag_number,
        status="Active",
        check_in_time=datetime.now(timezone.utc)
    )
    db.add(new_log)
    db.commit()
    return {"status": "Success"}

@app.post("/api/workers/ad-hoc")
def worker_adhoc_check_in(req: AdHocWorkerRequest, db: Session = Depends(get_db)):
    """Registers and instantly checks in an unexpected contractor (like the AC guy)."""
    # 1. Create the profile
    new_worker = visitor_models.VisitorProfile(
        full_name=req.full_name, phone_number=req.phone_number, visitor_type="Contractor"
    )
    db.add(new_worker)
    db.commit()
    db.refresh(new_worker)
    
    # 2. Check them in immediately
    new_log = visitor_models.VisitLog(
        visitor_id=new_worker.id,
        host_department="Maintenance",
        purpose_of_visit=req.purpose,
        pass_number=req.tag_number,
        status="Active",
        check_in_time=datetime.now(timezone.utc)
    )
    db.add(new_log)
    db.commit()
    return {"status": "Success"}
@app.post("/api/visitors/upload-roster")
async def upload_roster(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Handles the manual administrative upload of student/parent rosters via CSV."""
    contents = await file.read()
    buffer = io.StringIO(contents.decode('utf-8'))
    reader = csv.DictReader(buffer)
    
    added_count = 0
    for row in reader:
        # Expected CSV schema: admission_no, student_name, parent_name, parent_phone
        adm_no = row.get('admission_no')
        p_name = row.get('parent_name')
        p_phone = row.get('parent_phone')
        
        if not adm_no or not p_name or not p_phone:
            continue
            
        existing = db.query(visitor_models.VisitorProfile).filter(
            visitor_models.VisitorProfile.phone_number == p_phone
        ).first()
        
        if not existing:
            # Generate a secure permanent token for the QR representation
            secure_token = f"SGS-QR-{secrets.token_hex(4).upper()}"
            
            new_profile = visitor_models.VisitorProfile(
                full_name=p_name,
                phone_number=p_phone,
                visitor_type="Parent",
                associated_student_id=adm_no,
                qr_access_token=secure_token,
                is_permanent_pass=True
            )
            db.add(new_profile)
            added_count += 1
            
    db.commit()
    return {"status": "Success", "message": f"Successfully updated roster. Added {added_count} new parent profiles."}


@app.post("/api/visitors/register")
def register_visitor(visitor: VisitorRegisterRequest, db: Session = Depends(get_db)):
    """Standard Gate Manual Registration (Creates a Pending Log instantly)"""
    existing = db.query(visitor_models.VisitorProfile).filter(
        visitor_models.VisitorProfile.phone_number == visitor.phone_number
    ).first()
    
    if not existing:
        existing = visitor_models.VisitorProfile(
            full_name=visitor.full_name,
            phone_number=visitor.phone_number,
            visitor_type=visitor.visitor_type
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)
        
    # Check if they already have an active/pending log to prevent double entry
    active_log = db.query(visitor_models.VisitLog).filter(
        visitor_models.VisitLog.visitor_id == existing.id,
        visitor_models.VisitLog.check_out_time == None
    ).first()
    
    if not active_log:
        new_log = visitor_models.VisitLog(visitor_id=existing.id, status="Pending")
        db.add(new_log)
        db.commit()
        
    return {"status": "Success", "message": "Visitor sent to Reception Dropdown."}


@app.post("/api/visitors/register-site-access")
def register_site_access(req: SiteAccessCreate, db: Session = Depends(get_db)):
    """Worker Workflow: Direct checkout pass generation bypassing Reception"""
    existing = db.query(visitor_models.VisitorProfile).filter(
        visitor_models.VisitorProfile.phone_number == req.phone_number
    ).first()
    
    if not existing:
        existing = visitor_models.VisitorProfile(
            full_name=req.full_name, phone_number=req.phone_number, visitor_type=req.visitor_type
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)
        
    new_log = visitor_models.VisitLog(
        visitor_id=existing.id, host_department=req.host_department,
        purpose_of_visit=req.purpose_of_visit, pass_number=req.pass_number, status="Site Access"
    )
    db.add(new_log)
    db.commit()
    return {"status": "Success", "message": "Site access registered successfully."}


@app.post("/api/visitors/qr-scan")
def process_qr_scan(req: QRScanActionRequest, db: Session = Depends(get_db)):
    """Processes incoming camera token scans from the Main Gate."""
    profile = db.query(visitor_models.VisitorProfile).filter(
        visitor_models.VisitorProfile.qr_access_token == req.token
    ).first()
    
    if not profile:
        raise HTTPException(status_code=404, detail="Invalid QR Pass Token.")
        
    # Block blacklisted profiles immediately
    if profile.is_blacklisted:
        raise HTTPException(status_code=403, detail="Access Denied: Profile Blacklisted.")

    # Check for active records
    existing_log = db.query(visitor_models.VisitLog).filter(
        visitor_models.VisitLog.visitor_id == profile.id,
        visitor_models.VisitLog.check_out_time == None
    ).first()
    
    if existing_log:
        return {"status": "Duplicate", "message": f"{profile.full_name} is already marked active on campus."}

    if req.routing_action == "Zone Access":
        # Bypasses front office display entirely
        new_log = visitor_models.VisitLog(
            visitor_id=profile.id,
            host_department="Perimeter",
            purpose_of_visit=f"Routine Drop/Pick (Adm: {profile.associated_student_id})",
            status="Zone Access"
        )
    else:
        # Routable action sends them to the Front Office Expected Arrivals
        new_log = visitor_models.VisitLog(
            visitor_id=profile.id,
            status="Pending"
        )
        
    db.add(new_log)
    db.commit()
    return {"status": "Success", "parent_name": profile.full_name, "student_id": profile.associated_student_id}


@app.post("/api/visitors/{log_id}/check-in-upgrade")
def check_in_upgrade(log_id: int, request: CheckInRequest, db: Session = Depends(get_db)):
    """Reception picks up a Pending log and elevates it to Active with details."""
    log = db.query(visitor_models.VisitLog).filter(visitor_models.VisitLog.id == log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="Active entry window not found.")
        
    log.host_department = request.host_department
    log.purpose_of_visit = request.purpose_of_visit
    log.pass_number = request.pass_number
    log.status = "Active" # Shifts record to the Timed Live Queue
    log.check_in_time = datetime.now(timezone.utc) # Refresh timer start to precise check-in execution
    
    db.commit()
    return {"status": "Success", "message": "Pass initialized successfully."}


@app.get("/api/visitors/active")
def get_active_visitors(db: Session = Depends(get_db)):
    """Fetches everything currently inside the perimeter boundaries."""
    # Automated clean-up routine: Auto-checkout Zone Access records older than 30 minutes
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
    stale_zones = db.query(visitor_models.VisitLog).filter(
        visitor_models.VisitLog.status == "Zone Access",
        visitor_models.VisitLog.check_in_time < cutoff,
        visitor_models.VisitLog.check_out_time == None
    ).all()
    
    for stale in stale_zones:
        stale.check_out_time = datetime.now(timezone.utc)
        stale.status = "Checked Out"
    if stale_zones:
        db.commit()

    active_logs = db.query(visitor_models.VisitLog).filter(
        visitor_models.VisitLog.check_out_time == None
    ).all()
    
    roster = []
    for log in active_logs:
        visitor = db.query(visitor_models.VisitorProfile).filter(visitor_models.VisitorProfile.id == log.visitor_id).first()
        roster.append({
            "id": log.id,
            "visitor_name": visitor.full_name if visitor else "Unknown",
            "host_department": log.host_department or "Unassigned",
            "purpose_of_visit": log.purpose_of_visit or "Awaiting Processing",
            "pass_number": log.pass_number or "Pending",
            "status": log.status,
            "check_in_time": log.check_in_time.isoformat() if log.check_in_time else None
        })
    return {"status": "Success", "live_roster": roster}


@app.get("/api/visitors/pending")
def get_pending_visitors(db: Session = Depends(get_db)):
    """Fetches only active entries marked explicitly as Pending from the main gate."""
    pending_logs = db.query(visitor_models.VisitLog).filter(
        visitor_models.VisitLog.status == "Pending",
        visitor_models.VisitLog.check_out_time == None
    ).all()
    
    results = []
    for log in pending_logs:
        visitor = db.query(visitor_models.VisitorProfile).filter(visitor_models.VisitorProfile.id == log.visitor_id).first()
        if visitor:
            results.append({
                "log_id": log.id,
                "visitor_name": visitor.full_name,
                "visitor_type": visitor.visitor_type
            })
    return {"status": "Success", "pending": results}


@app.post("/api/visitors/logs/{log_id}/check-out")
def check_out_visitor(log_id: int, db: Session = Depends(get_db)):
    log = db.query(visitor_models.VisitLog).filter(visitor_models.VisitLog.id == log_id).first()
    if not log:
        return {"status": "Failed"}
    
    log.check_out_time = datetime.now(timezone.utc)
    log.status = "Checked Out"
    db.commit()
    return {"status": "Success", "message": "Checked out"}

@app.get("/api/visitors/profiles")
def get_all_profiles(db: Session = Depends(get_db)):
    """Fetches all permanent parent profiles to generate their QR badges."""
    profiles = db.query(visitor_models.VisitorProfile).filter(
        visitor_models.VisitorProfile.is_permanent_pass == True
    ).all()
    
    results = []
    for p in profiles:
        results.append({
            "name": p.full_name, 
            "student_id": p.associated_student_id, 
            "token": p.qr_access_token
        })
    return {"status": "Success", "profiles": results}

    # Tell FastAPI to serve your local files
@app.get("/security")
def read_gate():
    return FileResponse("security_gate.html")

@app.get("/reception")
def read_reception():
    return FileResponse("Reception_Master.html")  # Changed to match capital R and M

@app.get("/admin")
def read_admin():
    return FileResponse("admin_dashboard.html")
@app.get("/maintenance")
def read_maintenance():
    return FileResponse("maintenance_dashboard.html")  
@app.post("/api/workers/upload-roster")
async def upload_worker_roster(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Handles bulk upload of daily laborers via CSV."""
    contents = await file.read()
    buffer = io.StringIO(contents.decode('utf-8'))
    reader = csv.DictReader(buffer)
    
    added_count = 0
    for row in reader:
        # Expected CSV schema: worker_name, worker_phone
        w_name = row.get('worker_name')
        w_phone = row.get('worker_phone')
        
        if not w_name or not w_phone:
            continue
            
        existing = db.query(visitor_models.VisitorProfile).filter(
            visitor_models.VisitorProfile.phone_number == w_phone
        ).first()
        
        if not existing:
            new_worker = visitor_models.VisitorProfile(
                full_name=w_name,
                phone_number=w_phone,
                visitor_type="Worker",
                is_permanent_pass=False # Workers use supervisor check-in, not QR codes
            )
            db.add(new_worker)
            added_count += 1
            
    db.commit()
    return {"status": "Success", "message": f"Successfully added {added_count} pre-registered workers."}  