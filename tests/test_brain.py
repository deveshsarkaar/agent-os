
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.brain import store
def _db():
    e=create_engine("sqlite://")
    return sessionmaker(bind=e)()
def test_upsert_same_title_one_row_updates():
    db=_db()
    a=store.upsert_document(db,1,"policy","Timing","9 to 6")
    b=store.upsert_document(db,1,"policy","Timing","10 to 7")
    assert a==b and store.search(db,1,"timing")[0]["snippet"]=="10 to 7"
def test_search_tenant_scoped_and_context():
    db=_db()
    store.upsert_document(db,1,"project","Sky Heights","2 BHK price band")
    assert store.search(db,2,"Sky")==[] and store.context_block(db,2,"Sky")==""
    assert len(store.context_block(db,1,"Sky",max_chars=10))<=10
    assert store.context_block(db,1,"nomatchxyz")==""
def test_cross_tenant_delete_false():
    db=_db()
    i=store.upsert_document(db,1,"policy","Refund","policy")
    assert store.delete_document(db,2,i) is False and store.delete_document(db,1,i) is True
