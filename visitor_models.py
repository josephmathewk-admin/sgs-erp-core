from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime, timezone

Base = declarative_base()

class VisitorProfile(Base):
    __tablename__ = "visitor_profiles"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, index=True)
    phone_number = Column(String, unique=True, index=True)
    visitor_type = Column(String) # Guest, Parent, Vendor, Worker
    
    # QR Custom Extensions
    qr_access_token = Column(String, unique=True, index=True, nullable=True) # Unique generated secure token
    associated_student_id = Column(String, nullable=True) # Admission Number (e.g., SGS-2023-405)
    
    # Optional fields
    photo_url = Column(String, nullable=True)
    id_proof_number = Column(String, nullable=True) 
    vehicle_number = Column(String, nullable=True)
    
    is_permanent_pass = Column(Boolean, default=False)
    is_blacklisted = Column(Boolean, default=False)

class VisitLog(Base):
    __tablename__ = "visit_logs"

    id = Column(Integer, primary_key=True, index=True)
    visitor_id = Column(Integer, ForeignKey("visitor_profiles.id"))
    
    host_department = Column(String, nullable=True)
    purpose_of_visit = Column(String, nullable=True)
    
    pass_number = Column(String, nullable=True) # e.g., PASS-1024, SITE-4921
    status = Column(String, default="Pending") # Pending, Active, Zone Access, Site Access, Checked Out
    
    check_in_time = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    check_out_time = Column(DateTime, nullable=True)