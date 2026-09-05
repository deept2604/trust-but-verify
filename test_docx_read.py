#!/usr/bin/env python3
from docx import Document

doc_path = "Files By Regodit/2. Company policies/Regodit_information_security_policy_v1.0.docx"
doc = Document(doc_path)

for para in doc.paragraphs:
    print(para.text)
