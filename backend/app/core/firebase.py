import logging
import os
from functools import lru_cache

import firebase_admin
from firebase_admin import credentials, firestore

logger = logging.getLogger(__name__)


def init_firebase() -> firebase_admin.App:
    """Initialize Firebase Admin SDK once using service account JSON or GCP ADC."""
    if firebase_admin._apps:
        return firebase_admin.get_app()

    project_id = os.getenv("GCP_PROJECT_ID", "gcp-ai-st")
    cred_path = os.getenv("FIREBASE_CREDENTIALS_PATH")

    if cred_path and os.path.exists(cred_path):
        cred = credentials.Certificate(cred_path)
        logger.info("Initializing Firebase Admin with service account: %s", cred_path)
    else:
        cred = credentials.ApplicationDefault()
        logger.info("Initializing Firebase Admin with GCP Application Default Credentials")

    return firebase_admin.initialize_app(cred, {"projectId": project_id})


@lru_cache(maxsize=1)
def get_firestore_client():
    """Return a cached Firestore Native client."""
    init_firebase()
    return firestore.client()
