from firebase_admin import auth
from app.core.firebase import init_firebase
from app.services import firestore_service

init_firebase()

TEST_USERS = [
    ("admin@smartpv.test", "TestPass123!", "Admin User", "admin", None),
    ("doctor@smartpv.test", "TestPass123!", "Dr. Priya Sharma", "doctor", "Cardiology"),
    ("patient@smartpv.test", "TestPass123!", "Rohan Verma", "patient", None),
]

for email, password, full_name, role, department in TEST_USERS:
    try:
        user = auth.get_user_by_email(email)
    except auth.UserNotFoundError:
        user = auth.create_user(email=email, password=password, display_name=full_name)

    firestore_service.upsert_user_profile(
        uid=user.uid,
        email=email,
        full_name=full_name,
        role=role,
        department=department,
    )
    firestore_service.set_user_role(uid=user.uid, role=role, department=department)
    print(f"Ready: {role:8s} | {email:22s} | uid={user.uid}")
