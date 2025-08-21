from indexing.VectorDB import SimpleVectorDB
import pickle

with open('./data/kctc_dp_all_parsing.pkl', 'rb') as f:
    docs = pickle.load(f)

db = SimpleVectorDB(proj_name="kctc_dp_all_parsing")
db.create_db(docs)
