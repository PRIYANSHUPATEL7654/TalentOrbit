from app.resume_storage import validate_resume_file

tests = [
    ("valid.pdf", b"%PDF-1.7 sample"),
    ("fake.pdf", b"not a pdf"),
    ("resume.txt", b"sample text"),
]

for filename, data in tests:
    try:
        result = validate_resume_file(filename, data)
        print(f"{filename}: ACCEPTED - {result}")
    except ValueError as error:
        print(f"{filename}: REJECTED - {error}")
