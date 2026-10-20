#!/usr/bin/env python3
"""
Manually create AI-related database tables for Phase B:
- ai_model_configs
- ai_executions
- ai_execution_token_usage

Using SQLAlchemy models defined in models.py
"""
import datetime
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Text, Float, Boolean, ForeignKey, Index
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

# Import from project config
import sys
sys.path.insert(0, '.')
from database import SQLALCHEMY_DATABASE_URL, Base, SessionLocal

# Create tables using models from models.py
from models import AIModelConfig, AIExecution, AIExecutionTokenUsage

def create_tables():
    """Create all AI tables in the database"""
    engine = create_engine(SQLALCHEMY_DATABASE_URL)
    
    # Create tables
    Base.metadata.create_all(bind=engine, tables=[
        AIModelConfig.__table__,
        AIExecution.__table__,
        AIExecutionTokenUsage.__table__
    ])
    
    print("Successfully created AI tables:")
    print("- ai_model_configs")
    print("- ai_executions")
    print("- ai_execution_token_usage")

if __name__ == "__main__":
    create_tables()
