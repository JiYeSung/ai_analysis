# simple_vector_db.py
import os
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings  # 또는 다른 거
import pickle

class SimpleVectorDB:
    def __init__(self, db_path="./db/faiss", proj_name="default", embedding_model=None):
        self.db_path = db_path
        self.index_path = os.path.join(db_path, proj_name)
        os.makedirs(self.index_path, exist_ok=True)

        self.embedder = embedding_model or OpenAIEmbeddings()  # 또는 UpstageEmbeddings 등

    def create_db(self, documents):
        db = FAISS.from_documents(documents, self.embedder)
        db.save_local(self.index_path)
        print(f"✅ DB 저장 완료: {self.index_path}")

    def load_db(self):
        return FAISS.load_local(self.index_path, self.embedder)
