# Experiment harness archive

These temporary harnesses were executed outside the repository. They are stored here as Markdown for review/reproduction; they are not product changes or a proposed replacement test suite. Database passwords/DSNs below are placeholders. Supply an isolated local snapshot and the existing dependencies as described in [08-reproduction.md](08-reproduction.md). If replaying a Python excerpt that uses an environment placeholder, import `os` and supply that variable. Local absolute paths document this machine and must be adapted on another host.

The browser audit shown here is the original script; the corrected run substituted port 8153 for 8151. Final captures wait for actual matter-detail data where necessary. The API sequences create and modify EXP-QA records and should not be run against the presentation database.

## baseline.py

```python
import psycopg,json,collections
from pathlib import Path
from psycopg.rows import dict_row
out=Path('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality/evidence')
queries={
'firms':"SELECT firm_id,name FROM firms ORDER BY firm_id",
'counts':"SELECT f.firm_id,f.name,(SELECT count(*) FROM clients x WHERE x.firm_id=f.firm_id) clients,(SELECT count(*) FROM matters x WHERE x.firm_id=f.firm_id) matters,(SELECT count(*) FROM documents x WHERE x.firm_id=f.firm_id) documents FROM firms f",
'statuses':"SELECT firm_id,status,count(*) FROM documents WHERE archived_at IS NULL GROUP BY firm_id,status ORDER BY 1,2",
'file_types':"SELECT firm_id,mime_type,count(*) FROM documents WHERE archived_at IS NULL GROUP BY 1,2 ORDER BY 1,3 DESC",
'empty_matters':"SELECT m.firm_id,m.matter_id,m.title,m.status FROM matters m LEFT JOIN documents d USING(matter_id) GROUP BY m.matter_id HAVING count(d.document_id)=0 ORDER BY 1,2",
'lookup_duplicates':"SELECT firm_id,list_key,lower(regexp_replace(trim(label),'\\s+',' ','g')) normalized,count(*),array_agg(value_key) keys FROM lookup_values WHERE active GROUP BY 1,2,3 HAVING count(*)>1",
'practice_values':"SELECT firm_id,practice_area,count(*) FROM matters GROUP BY 1,2 ORDER BY 1,2",
'lookup_practices':"SELECT firm_id,value_key,label,active FROM lookup_values WHERE list_key='practice_area' ORDER BY firm_id,label",
'duplicate_document_titles':"SELECT firm_id,matter_id,title,count(*) FROM documents WHERE archived_at IS NULL GROUP BY 1,2,3 HAVING count(*)>1 ORDER BY 4 DESC LIMIT 30",
'role_permissions':"SELECT firm_id,role_key,array_agg(permission ORDER BY permission) permissions FROM role_permissions GROUP BY 1,2 ORDER BY 1,2",
'personas':"SELECT m.firm_id,m.member_id,m.name,m.role,m.active,array_agg(r.role_key) roles FROM members m LEFT JOIN member_roles r USING(member_id) WHERE m.active GROUP BY m.member_id ORDER BY m.firm_id,m.member_id",
'access_modes':"SELECT m.firm_id,a.mode,count(*) FROM matters m JOIN matter_access a USING(matter_id) GROUP BY 1,2 ORDER BY 1,2",
'restricted':"SELECT m.firm_id,m.matter_id,m.title,p.allowed_members,(SELECT document_id FROM documents d WHERE d.matter_id=m.matter_id LIMIT 1) document_id FROM matters m JOIN permissions p USING(matter_id) WHERE p.restricted ORDER BY 1,2 LIMIT 25",
'indexes':"SELECT indexname,indexdef FROM pg_indexes WHERE tablename IN ('lookup_values','matters','matter_links','matter_members') ORDER BY tablename,indexname",
'orphans':"SELECT (SELECT count(*) FROM documents d LEFT JOIN matters m USING(matter_id) WHERE d.matter_id IS NOT NULL AND m.matter_id IS NULL) orphan_documents,(SELECT count(*) FROM matter_members mm LEFT JOIN members m USING(member_id) WHERE m.member_id IS NULL) orphan_memberships",
'store_columns':"SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' AND (column_name LIKE '%uri%' OR column_name LIKE '%path%') ORDER BY table_name,column_name",
}
results={}
with psycopg.connect(host='127.0.0.1',port=55432,user='legal',password=os.environ['AUDIT_OWNER_PASSWORD'],dbname='precentis_quality_exp_20261026',row_factory=dict_row) as c:
 c.execute('SET default_transaction_read_only=on');c.commit()
 for name,q in queries.items():
  try:results[name]=c.execute(q).fetchall();c.commit()
  except Exception as e:results[name]={'error':str(e)};c.rollback()
(out/'baseline.json').write_text(json.dumps(results,indent=2,default=str))
for k in ['counts','statuses','file_types','lookup_duplicates','access_modes','orphans']:print(k,json.dumps(results[k],default=str))
```

## api_experiments.py

```python
import httpx,json,time,psycopg,collections,concurrent.futures,hashlib
from pathlib import Path
from psycopg.rows import dict_row
OUT=Path('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality/evidence')
base='http://127.0.0.1:8150'; results=[];c=httpx.Client(base_url=base,timeout=120)
def req(name,method,path,who='MEM-00004',**kw):
 t=time.monotonic();r=c.request(method,path,headers={'X-Member-Id':who} if who else {},**kw)
 try:body=r.json()
 except Exception:body={'bytes':len(r.content),'content_type':r.headers.get('content-type'),'sha256':hashlib.sha256(r.content).hexdigest()}
 results.append({'experiment':name,'method':method,'path':path,'actor':who,'status':r.status_code,'elapsed_ms':round((time.monotonic()-t)*1000),'response':body});(OUT/'api-experiments.json').write_text(json.dumps(results,indent=2,default=str));print(name,r.status_code,flush=True);return r,body
r,b=req('anonymous matters','GET','/api/matters',None)
_,lists=req('controlled vocabularies','GET','/api/lookups')
_,cls=req('accessible clients','GET','/api/clients?limit=100')
client=next(x['client_id'] for x in cls['items'] if x.get('status','active')=='active')
payload={'title':'EXP-QA-20261026 intake','client_id':client,'practice_area':'Corporate','access_mode':'team'}
for who in ['MEM-00014','MEM-00016','MEM-00020','MEM-00022']:
 req('matter creation '+who,'POST','/api/matters',who,json=payload)
_,made=req('partner creates default-lead matter','POST','/api/matters',json=payload);mid=made.get('matter_id')
if mid:
 req('created matter persisted default lead','GET',f'/api/matters/{mid}')
 req('outsider cannot manage team','PUT',f'/api/matters/{mid}/team/MEM-00020','MEM-00016',json={'role':'Paralegal'})
 req('lead adds member','PUT',f'/api/matters/{mid}/team/MEM-00016',json={'role':'Associate'})
 req('new member cannot promote self','PUT',f'/api/matters/{mid}/team/MEM-00016','MEM-00016',json={'role':'Lead'})
 req('self relation rejected','POST',f'/api/matters/{mid}/related',json={'related_matter_id':mid,'relation':'related'})
 # Simulate a retried request using the exact same request body.
 req('identical create retry','POST','/api/matters',json=payload)
 p=dict(payload,title='EXP-QA-20261026 two leads',team=[{'member_id':'MEM-00016','role':'Lead'}])
 _,two=req('team entry can introduce second lead','POST','/api/matters',json=p)
 if two.get('matter_id'):req('persisted two-lead team','GET',f"/api/matters/{two['matter_id']}")
 _,rv=req('get row version','GET',f'/api/matters/{mid}')
 version=rv.get('matter',{}).get('row_version')
 req('first concurrent edit','PATCH',f'/api/matters/{mid}',json={'row_version':version,'changes':{'title':payload['title']+' revised'}})
 req('stale edit rejected','PATCH',f'/api/matters/{mid}',json={'row_version':version,'changes':{'title':'EXP-QA stale overwrite'}})
 req('missing version edit','PATCH',f'/api/matters/{mid}',json={'changes':{'title':'EXP-QA no version overwrite'}})
# Confidential matter paths: insider, outsider and an unstaffed admin.
wall='MTR-2026-10000';doc='DOC-9854B6E47C'
for who in ['MEM-00004','MEM-00017','MEM-00002']:
 req('restricted matter '+who,'GET',f'/api/matters/{wall}',who)
 req('restricted document '+who,'GET',f'/api/documents/{doc}',who)
 req('restricted original '+who,'GET',f'/api/documents/{doc}/download',who)
 req('restricted preview '+who,'GET',f'/api/documents/{doc}/render',who)
 req('restricted command search '+who,'GET','/api/search?q=Acme',who)
 req('related matters '+who,'GET',f'/api/matters/{wall}/related',who)
# Cross-firm targeted object paths.
with psycopg.connect(host='127.0.0.1',port=55432,user='legal',password=os.environ['AUDIT_OWNER_PASSWORD'],dbname='precentis_quality_exp_20261026',row_factory=dict_row) as db:
 foreign=db.execute("SELECT matter_id FROM matters WHERE firm_id='FIRM-00003' ORDER BY matter_id LIMIT 1").fetchone()['matter_id']
 foreign_doc=db.execute("SELECT document_id FROM documents WHERE firm_id='FIRM-00003' ORDER BY document_id LIMIT 1").fetchone()['document_id']
req('cross-firm matter denied','GET',f'/api/matters/{foreign}')
req('cross-firm document denied','GET',f'/api/documents/{foreign_doc}')
req('cross-firm download denied','GET',f'/api/documents/{foreign_doc}/download')
req('cross-firm render denied','GET',f'/api/documents/{foreign_doc}/render')
if mid:
 req('cross-firm related creation denied','POST',f'/api/matters/{mid}/related',json={'related_matter_id':foreign,'relation':'related'})
# Empty practice taxonomy: create one canonical value only on snapshot and challenge normalization.
for label,key in [('Litigation','qa_litigation'),(' litigation ','qa_litigation_duplicate'),('LITIGATION','qa_litigation_upper')]:
 req('lookup normalization '+key,'POST','/api/lookups/practice_area/values','MEM-00002',json={'label':label,'value_key':key})
req('unauthorized lookup change','POST','/api/lookups/practice_area/values','MEM-00016',json={'label':'Unauthorized','value_key':'qa_bad'})
# Verify role and lead state from actual database, not only response.
with psycopg.connect(host='127.0.0.1',port=55432,user='legal',password=os.environ['AUDIT_OWNER_PASSWORD'],dbname='precentis_quality_exp_20261026',row_factory=dict_row) as db:
 saved={}
 for k,q in {'experiment_matters':"SELECT m.matter_id,m.title,m.status,m.created_by_member_id,array_agg(mm.member_id||':'||mm.role_on_matter) team FROM matters m LEFT JOIN matter_members mm USING(matter_id) WHERE m.title LIKE 'EXP-QA%' GROUP BY m.matter_id ORDER BY m.matter_id",'creator_roles':"SELECT role_key FROM member_roles WHERE member_id='MEM-00004'",'audit_events':"SELECT action,object_id,outcome FROM audit_events WHERE object_id LIKE 'MTR-%' ORDER BY seq DESC LIMIT 25"}.items():
  try:saved[k]=db.execute(q).fetchall();db.commit()
  except Exception as e:saved[k]={'error':str(e)};db.rollback()
 (OUT/'api-persistence.json').write_text(json.dumps(saved,indent=2,default=str))
# Verify DB enforcement independently of API filtering.
rls=[]
with psycopg.connect(host='127.0.0.1',port=55432,user='precentis_app',password=os.environ['AUDIT_APP_PASSWORD'],dbname='precentis_quality_exp_20261026',row_factory=dict_row) as db:
 for firm in ['','FIRM-00002','FIRM-00003','FIRM-00002','']:
  db.execute("SELECT set_config('app.firm_id',%s,false)",(firm,));rows=db.execute('SELECT firm_id,count(*) n FROM documents GROUP BY firm_id').fetchall();rls.append({'context':firm,'document_rows':rows})
(OUT/'rls-experiments.json').write_text(json.dumps(rls,indent=2))
print('saved',len(results),'HTTP experiments')
```

## upload_experiments.py

```python
import httpx,json,io,zipfile,time
from pathlib import Path
out=Path('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality/evidence/upload-experiments.json');c=httpx.Client(base_url='http://127.0.0.1:8150',headers={'X-Member-Id':'MEM-00004'},timeout=180);results=[]
def save(n,r):
 try:b=r.json()
 except Exception:b=r.text[:1000]
 results.append({'experiment':n,'status':r.status_code,'response':b});out.write_text(json.dumps(results,indent=2));print(n,r.status_code, str(b)[:500],flush=True);return b
mid='MTR-2026-10000'
clean=b'CONFIDENTIAL - SYNTHETIC EXPERIMENT ONLY\nMatter: Acme Technologies Series B.\nThe subscription price is USD 4,200,000.\nNo party may disclose the pricing terms without written consent.\nIdentifier: QA-20261026-EXACT-7319.'
def upload(n,files,who=None):
 return save(n,c.post('/api/uploads/batches',headers={'X-Member-Id':who} if who else None,data={'matter_id':mid},files=files))
b=upload('clean text plus corrupt Word batch',[('files',('QA-clean.txt',clean,'text/plain')),('files',('QA-corrupt.docx',b'This is not a Word archive','application/vnd.openxmlformats-officedocument.wordprocessingml.document'))])
if 'batch_id' in b:
 save('mixed batch process',c.post(f"/api/uploads/batches/{b['batch_id']}/run"));save('mixed batch persisted state',c.get(f"/api/uploads/batches/{b['batch_id']}"))
b=upload('duplicate same content upload',[('files',('QA-clean.txt',clean,'text/plain'))])
if 'batch_id' in b:save('duplicate processing',c.post(f"/api/uploads/batches/{b['batch_id']}/run"))
upload('unsupported executable upload',[('files',('QA-test.exe',b'MZ synthetic harmless fixture','application/octet-stream'))])
upload('zero byte upload',[('files',('QA-empty.txt',b'','text/plain'))])
upload('read-only user upload',[('files',('QA-readonly.txt',clean,'text/plain'))],who='MEM-00022')
s=io.BytesIO()
with zipfile.ZipFile(s,'w') as z:z.writestr('../QA-escape.txt',clean)
upload('zip parent path upload',[('files',('QA-traversal.zip',s.getvalue(),'application/zip'))])
save('indexed identifier search',c.get('/api/search',params={'q':'QA-20261026-EXACT-7319'}))
```

## followups.py

```python
import httpx,json,psycopg,zipfile,io
from pathlib import Path
from psycopg.rows import dict_row
OUT=Path('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality/evidence');c=httpx.Client(base_url='http://127.0.0.1:8150',headers={'X-Member-Id':'MEM-00004'},timeout=120);results=[]
def save(name,r):
 try:b=r.json()
 except:b=r.text[:500]
 results.append({'experiment':name,'status':r.status_code,'response':b});(OUT/'followup-experiments.json').write_text(json.dumps(results,indent=2,default=str));print(name,r.status_code,str(b)[:180],flush=True);return b
# Repeat the first successful text upload, now genuinely duplicate bytes and filename.
clean=b'CONFIDENTIAL - SYNTHETIC EXPERIMENT ONLY\nMatter: Acme Technologies Series B.\nThe subscription price is USD 4,200,000.\nNo party may disclose the pricing terms without written consent.\nIdentifier: QA-20261026-EXACT-7319.'
b=save('repeat successful upload same bytes',c.post('/api/uploads/batches',data={'matter_id':'MTR-2026-10000'},files=[('files',('QA-clean.txt',clean,'text/plain'))]))
if b.get('batch_id'):save('repeat upload processing',c.post('/api/uploads/batches/'+b['batch_id']+'/run'))
# A zip-signature Word file with malformed OOXML reaches parser failure handling.
z=io.BytesIO()
with zipfile.ZipFile(z,'w') as f:
 f.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
 f.writestr('word/document.xml','<broken')
b=save('malformed OOXML batch',c.post('/api/uploads/batches',data={'matter_id':'MTR-2026-10000'},files=[('files',('QA-invalid-ooxml.docx',z.getvalue(),'application/vnd.openxmlformats-officedocument.wordprocessingml.document'))]))
if b.get('batch_id'):save('malformed OOXML processing',c.post('/api/uploads/batches/'+b['batch_id']+'/run'));save('malformed OOXML final status',c.get('/api/uploads/batches/'+b['batch_id']))
# Distinct spellings of a controlled value are accepted in matter metadata.
for v in ['Corporate','corporate']:
 save('practice value '+v,c.post('/api/matters',json={'title':'EXP-QA taxonomy '+v,'client_id':'CLI-00002','practice_area':v}))
with psycopg.connect(host='127.0.0.1',port=55432,user='legal',password=os.environ['AUDIT_OWNER_PASSWORD'],dbname='legal_memory_ctx',row_factory=dict_row) as db:
 q={
 'matter_types':"SELECT firm_id,matter_type,count(*) FROM matters GROUP BY 1,2 ORDER BY 1,2",
 'matter_titles_duplicates':"SELECT firm_id,lower(trim(title)),count(*) FROM matters GROUP BY 1,2 HAVING count(*)>1",
 'lead_counts':"SELECT m.firm_id,m.matter_id,m.title,count(*) FILTER (WHERE lower(mm.role_on_matter)='lead' AND (mm.ended_at IS NULL OR mm.ended_at>=current_date)) leads FROM matters m LEFT JOIN matter_members mm USING(matter_id) GROUP BY m.matter_id HAVING count(*) FILTER (WHERE lower(mm.role_on_matter)='lead' AND (mm.ended_at IS NULL OR mm.ended_at>=current_date))<>1",
 'practice_label_unique_constraint':"SELECT indexname,indexdef FROM pg_indexes WHERE tablename='lookup_values'",
 'baseline_documents_complete':"SELECT firm_id,count(*),count(*) FILTER (WHERE document_type IS NULL) unclassified,count(*) FILTER (WHERE source_uri IS NULL OR source_uri='') missing_uri FROM documents GROUP BY 1",
 }
 data={k:db.execute(v).fetchall() for k,v in q.items()};(OUT/'baseline-followups.json').write_text(json.dumps(data,indent=2,default=str));print(json.dumps(data,default=str)[:1700])
```

## related_and_auth.py

```python
import httpx,json,psycopg
from pathlib import Path
from psycopg.rows import dict_row
out=Path('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality/evidence');c=httpx.Client(base_url='http://127.0.0.1:8150',headers={'X-Member-Id':'MEM-00004'},timeout=60);rows=[]
def do(name,method,path,**kw):
 r=c.request(method,path,**kw)
 try:b=r.json()
 except:b=r.text
 rows.append({'experiment':name,'status':r.status_code,'response':b});print(name,r.status_code);return b
first='MTR-2026-10257';second='MTR-2026-10258'
do('higher-ID matter is appeal of lower-ID matter','POST',f'/api/matters/{second}/related',json={'related_matter_id':first,'relation':'appeal_of','note':'Second matter is the appeal; first matter is original proceeding (synthetic experiment).'} )
do('repeat related request','POST',f'/api/matters/{second}/related',json={'related_matter_id':first,'relation':'appeal_of'})
do('related list original perspective','GET',f'/api/matters/{first}/related');do('related list appeal perspective','GET',f'/api/matters/{second}/related')
do('associate password invite denied','POST','/api/auth/members/MEM-00003/password-invite',headers={'X-Member-Id':'MEM-00016'})
do('associate MFA reset denied','DELETE','/api/auth/members/MEM-00003/mfa',headers={'X-Member-Id':'MEM-00016'})
with psycopg.connect(host='127.0.0.1',port=55432,user='legal',password=os.environ['AUDIT_OWNER_PASSWORD'],dbname='precentis_quality_exp_20261026',row_factory=dict_row) as db:
 rows.append({'experiment':'persisted directional edge','rows':db.execute('SELECT matter_id,related_matter_id,relation,note FROM matter_links WHERE matter_id=%s AND related_matter_id=%s',(first,second)).fetchall()})
(out/'related-and-auth.json').write_text(json.dumps(rows,indent=2,default=str))
```

## document_experiments.py

```python
import psycopg,json,httpx,io,zipfile,subprocess,hashlib
from pathlib import Path
from psycopg.rows import dict_row
from docx import Document
from lxml import etree
from pypdf import PdfReader
from urllib.parse import unquote,urlparse
OUT=Path('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality');c=httpx.Client(base_url='http://127.0.0.1:8150',headers={'X-Member-Id':'MEM-00004'},timeout=120)
with psycopg.connect(host='127.0.0.1',port=55432,user='legal',password=os.environ['AUDIT_OWNER_PASSWORD'],dbname='precentis_quality_exp_20261026',row_factory=dict_row) as db:
 docs=db.execute("""SELECT * FROM (SELECT d.document_id,d.title,d.source_uri,m.practice_area,m.matter_type,m.matter_id,m.title matter_title,row_number() OVER (PARTITION BY m.practice_area ORDER BY d.document_id) n FROM documents d JOIN matters m USING(matter_id) JOIN permissions p USING(matter_id) WHERE d.firm_id='FIRM-00002' AND d.mime_type LIKE '%wordprocessingml%' AND (NOT p.restricted OR 'MEM-00004'=ANY(p.allowed_members))) x WHERE n<=2 ORDER BY practice_area,n""").fetchall()
results=[]
for i,x in enumerate(docs):
 src=Path(unquote(urlparse(x.pop('source_uri')).path));raw=src.read_bytes();d=Document(io.BytesIO(raw));z=zipfile.ZipFile(io.BytesIO(raw));ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'};xml=etree.fromstring(z.read('word/document.xml'))
 x.update({'paragraphs':len(d.paragraphs),'tables':len(d.tables),'body_words':len(' '.join(p.text for p in d.paragraphs).split()),'header_parts':len([n for n in z.namelist() if n.startswith('word/header')]),'footer_parts':len([n for n in z.namelist() if n.startswith('word/footer')]),'footnotes_part':'word/footnotes.xml' in z.namelist(),'numbered_paragraphs':len(xml.findall('.//w:numPr',ns)),'explicit_page_breaks':len(xml.findall('.//w:br[@w:type="page"]',ns)),'source_sha256':hashlib.sha256(raw).hexdigest()})
 # The existing extractor's ordering and physical-page mapping.
 import sys
 sys.path.insert(0,'/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval')
 from app.ingest.extractors.docx import DocxExtractor
 extracted=DocxExtractor().extract_structured(str(src));x['extraction_pages']=extracted.page_count
 sequence=[]
 for node in xml.find('w:body',ns):
  if etree.QName(node).localname=='tbl':sequence.append(('table',' '.join(node.xpath('.//w:t/text()',namespaces=ns))))
  elif etree.QName(node).localname=='p':sequence.append(('paragraph',' '.join(node.xpath('.//w:t/text()',namespaces=ns))))
 x['source_has_table_before_later_body_text']=any(t=='table' and any(t2=='paragraph' and s2.strip() for t2,s2 in sequence[k+1:]) for k,(t,s) in enumerate(sequence))
 x['extractor_appends_tables_after_body']=bool(x['tables'])
 r=c.get(f"/api/documents/{x['document_id']}/render");x['render_status']=r.status_code
 if r.status_code==200:
  pdf=PdfReader(io.BytesIO(r.content));x['rendered_pages']=len(pdf.pages);x['page_sizes']=[{'width':round(float(p.mediabox.width),1),'height':round(float(p.mediabox.height),1)} for p in pdf.pages];x['preview_text_words']=sum(len((p.extract_text() or '').split()) for p in pdf.pages)
  if i<4:
   p=OUT/'evidence'/f'document-sample-{i+1}.pdf';p.write_bytes(r.content);subprocess.run(['pdftoppm','-f','1','-singlefile','-scale-to','1500','-png',str(p),str(OUT/'images'/f'12-document-sample-{i+1}')],check=True,capture_output=True)
 else:x['error']=r.text
 results.append(x);print(x['document_id'],x['practice_area'],'pages',x['extraction_pages'],x.get('rendered_pages'),flush=True)
 (OUT/'evidence/document-experiments.json').write_text(json.dumps(results,indent=2,default=str))
```

## embedding_failure.py

```python
import os,json
from pathlib import Path
os.environ.update(DATABASE_URL=os.environ['AUDIT_OWNER_DSN'],APP_DATABASE_URL=os.environ['AUDIT_APP_DSN'],AUTH_DATABASE_URL=os.environ['AUDIT_AUTH_DSN'],DEFAULT_FIRM_ID='FIRM-00002',ENV='test',AUTH_ENABLED='false',DEV_DEFAULT_MEMBER='',WARM_MODELS='0',OBJECT_STORE_ROOT='/tmp/precentis-quality-20261026/object-store',REDIS_URL='redis://127.0.0.1:6380/15',AZURE_OPENAI_API_KEY='',GROQ_API_KEY='',GEMINI_API_KEY='',OPENAI_API_KEY='')
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.api.main import app
from app.db.connection import connect
from app.db.firm_context import use_firm
client=TestClient(app,headers={'X-Member-Id':'MEM-00004'})
raw=b'SYNTHETIC QA EMBEDDING OUTAGE 20261026.\n'+b'Clause 1: The purchaser must pay USD 4200000 on 30 November 2026.\n'*40
r=client.post('/api/uploads/batches',data={'matter_id':'MTR-2026-10000'},files=[('files',('QA-embedding-failure.txt',raw,'text/plain'))]);batch=r.json()
with patch('app.embeddings.pending.embed_pending_chunks',side_effect=RuntimeError('EXPERIMENT ONLY: embedding worker unavailable')) as mocked:
 run=client.post('/api/uploads/batches/'+batch['batch_id']+'/run');called=mocked.call_count
status=client.get('/api/uploads/batches/'+batch['batch_id']).json()
with use_firm('FIRM-00002'),connect() as db:
 counts=db.execute("SELECT count(*) AS chunks,count(*) FILTER(WHERE embedding IS NULL) missing_embeddings FROM chunks WHERE document_id IN (SELECT document_id FROM upload_batch_files WHERE batch_id=%s)",(batch['batch_id'],)).fetchone()
result={'experiment':'Injected embedding-stage outage','injection':'patched only embed_pending_chunks in experiment process; application source unchanged','batch_status_code':r.status_code,'run_status_code':run.status_code,'embedding_stage_calls':called,'run_result':run.json(),'persisted_status':status,'persisted_chunks':counts}
Path('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality/evidence/embedding-failure-experiment.json').write_text(json.dumps(result,indent=2,default=str))
print(json.dumps({'embedding_stage_calls':called,'run_status':run.json()['status'],'failed':run.json()['failed'],'chunks':counts}))
```

## fixture_context.py

```python
"""Experiment-only binding of legacy test constants to the snapshot's real users and client."""
def pytest_collection_modifyitems(items):
 for item in items:
  if item.module.__name__.endswith('test_password_mfa'):
   item.module.ADMIN='MEM-00002'
  if item.module.__name__.endswith('test_roles_and_access'):
   item.module.CLIENT='CLI-00002'
```

## browser_audit.cjs

```javascript
const {chromium,expect}=require('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/node_modules/@playwright/test');const fs=require('fs');
const root='/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality';
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});const records=[];let errors=[];
async function ctx(who,viewport={width:1440,height:1000}){const x=await browser.newContext({viewport,extraHTTPHeaders:{'X-Member-Id':who}});await x.addInitScript(id=>localStorage.setItem('precentis.persona',id),who);return x;}
const context=await ctx('MEM-00004');const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
async function snap(name){await page.screenshot({path:root+'/images/'+name+'.png',fullPage:true});fs.writeFileSync(root+'/evidence/'+name+'.txt',await page.locator('body').innerText());}
async function test(name,fn){try{await fn();records.push({name,result:'PASS'});}catch(e){records.push({name,result:'FAIL',error:e.message.slice(0,900)});}fs.writeFileSync(root+'/evidence/browser-experiments.json',JSON.stringify({records,errors},null,2));console.log(name,records.at(-1).result);}
await page.goto('http://127.0.0.1:8151/ui/matters');await expect(page.getByRole('button',{name:'New matter',exact:false})).toBeVisible();
await test('partner new matter form and datalists',async()=>{await page.getByRole('button',{name:'New matter',exact:false}).click();await expect(page.getByTestId('new-matter-dialog')).toBeVisible();await snap('02-new-matter');const fields=await page.getByTestId('new-matter-dialog').locator('input,select,textarea').evaluateAll(es=>es.map(e=>({tag:e.tagName,type:e.type,label:e.getAttribute('aria-label'),testid:e.getAttribute('data-testid')})));records.push({name:'new matter rendered controls',fields});await page.keyboard.press('Escape');});
await test('question mark opens contextual help',async()=>{await page.keyboard.press('?');await expect(page.getByTestId('shortcuts')).toBeVisible();await snap('03-shortcuts-help');await page.keyboard.press('Escape');});
for(const modifier of ['Meta','Control'])await test(modifier+' K opens global search',async()=>{await page.keyboard.press(modifier+'+k');await expect(page.getByRole('dialog')).toBeVisible();await snap('04-search-'+modifier.toLowerCase());await page.keyboard.press('Escape');});
await test('typing question mark does not open help',async()=>{await page.getByRole('button',{name:'New matter',exact:false}).click();await page.getByTestId('new-matter-title').fill('Typing');await page.getByTestId('new-matter-title').press('?');await expect(page.getByTestId('shortcuts')).toHaveCount(0);await expect(page.getByTestId('new-matter-title')).toHaveValue('Typing?');await page.keyboard.press('Escape');});
await test('all matter tabs render',async()=>{await page.goto('http://127.0.0.1:8151/ui/matters/MTR-2026-10000');await expect(page.getByText('Acme Technologies — Series B Financing',{exact:true}).last()).toBeVisible();await snap('05-matter-overview');for(const tab of ['Documents','Timeline','Deadlines','People','Notes','Related','Access']){let el=page.getByRole('button',{name:tab,exact:true});if(!await el.count())el=page.getByRole('tab',{name:tab,exact:true});await el.click();await page.waitForTimeout(300);await snap('06-matter-'+tab.toLowerCase());}});
await test('document original pages render',async()=>{await page.goto('http://127.0.0.1:8151/ui/documents/DOC-9854B6E47C');await page.waitForTimeout(2500);await snap('07-document-preview');records.push({name:'document canvas count',count:await page.locator('canvas').count()});});
await test('network failure shows recoverable matter state',async()=>{await page.route('**/api/matters/MTR-2026-10000',r=>r.abort('failed'));await page.goto('http://127.0.0.1:8151/ui/matters/MTR-2026-10000');await page.waitForTimeout(2000);await snap('08-network-failure');await page.unroute('**/api/matters/MTR-2026-10000');await page.reload();await expect(page.getByText('Acme Technologies — Series B Financing',{exact:true}).last()).toBeVisible();});
await test('mobile matter overview fits viewport',async()=>{await page.setViewportSize({width:390,height:844});await page.goto('http://127.0.0.1:8151/ui/matters/MTR-2026-10000');await page.waitForTimeout(1000);await snap('09-mobile-matter');const dims=await page.evaluate(()=>({viewport:innerWidth,body:document.body.scrollWidth,root:document.documentElement.scrollWidth}));records.push({name:'mobile width measurements',...dims});expect(dims.root).toBeLessThanOrEqual(390);});
await context.close();
const ac=await ctx('MEM-00016');const ap=await ac.newPage();await test('associate has no new-matter action',async()=>{await ap.goto('http://127.0.0.1:8151/ui/matters');await ap.waitForTimeout(1200);await expect(ap.getByRole('button',{name:'New matter',exact:false})).toHaveCount(0);await ap.screenshot({path:root+'/images/10-associate-matters.png',fullPage:true});fs.writeFileSync(root+'/evidence/10-associate-matters.txt',await ap.locator('body').innerText());});await ac.close();
const oc=await ctx('MEM-00017');const op=await oc.newPage();await test('outsider restricted matter renders denied state',async()=>{await op.goto('http://127.0.0.1:8151/ui/matters/MTR-2026-10000');await op.waitForTimeout(1200);await op.screenshot({path:root+'/images/11-restricted-denial.png',fullPage:true});fs.writeFileSync(root+'/evidence/11-restricted-denial.txt',await op.locator('body').innerText());await expect(op.getByText('Acme Technologies — Series B Financing',{exact:true})).toHaveCount(0);});await oc.close();
await browser.close();fs.writeFileSync(root+'/evidence/browser-experiments.json',JSON.stringify({records,errors},null,2));})();
```

## failure_ui.cjs

```javascript
const {chromium,expect}=require('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/node_modules/@playwright/test');const fs=require('fs');(async()=>{const b=await chromium.launch({channel:'chrome'});const c=await b.newContext({viewport:{width:1440,height:1000},extraHTTPHeaders:{'X-Member-Id':'MEM-00004'}});await c.addInitScript(()=>localStorage.setItem('precentis.persona','MEM-00004'));const p=await c.newPage();const root='/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality';const out=[];await p.route('**/api/matters/MTR-2026-10000',r=>r.abort('failed'));await p.goto('http://127.0.0.1:8153/ui/matters/MTR-2026-10000');await p.waitForTimeout(12000);let text=await p.locator('body').innerText();out.push({experiment:'network failure after retries',text});await p.screenshot({path:root+'/images/15-network-error-after-retries.png',fullPage:true});await p.unroute('**/api/matters/MTR-2026-10000');await p.reload();await expect(p.getByText('Acme Technologies — Series B Financing',{exact:true}).last()).toBeVisible();out.push({experiment:'reload after network recovery',result:'PASS'});await p.route('**/api/documents/DOC-9854B6E47C/render**',r=>r.fulfill({status:415,contentType:'application/json',body:JSON.stringify({detail:'Experiment: converter unavailable'})}));await p.goto('http://127.0.0.1:8153/ui/documents/DOC-9854B6E47C');await p.waitForTimeout(10000);text=await p.locator('body').innerText();out.push({experiment:'preview conversion failure',text,canvasCount:await p.locator('canvas').count()});await p.screenshot({path:root+'/images/16-preview-conversion-failure.png',fullPage:true});fs.writeFileSync(root+'/evidence/failure-ui-experiments.json',JSON.stringify(out,null,2));await b.close();})();
```

## ui_create.cjs

```javascript
const {chromium,expect}=require('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/node_modules/@playwright/test');const fs=require('fs');(async()=>{const b=await chromium.launch({channel:'chrome'});const c=await b.newContext({viewport:{width:1440,height:1000},extraHTTPHeaders:{'X-Member-Id':'MEM-00004'}});await c.addInitScript(()=>localStorage.setItem('precentis.persona','MEM-00004'));const p=await c.newPage();await p.goto('http://127.0.0.1:8153/ui/matters');await p.getByRole('button',{name:'New matter',exact:false}).click();await p.getByTestId('new-matter-title').fill('EXP-QA browser-created matter');await p.getByTestId('new-matter-practice').fill('Corporate');await p.getByTestId('new-matter-client').click();await p.getByTestId('new-matter-client-search').fill('Acme');await p.getByTestId('new-matter-client-option').filter({hasText:'Acme Technologies'}).first().click();await p.getByTestId('new-matter-submit').click();await expect(p.getByTestId('new-matter-dialog')).toHaveCount(0);await expect(p.getByText('EXP-QA browser-created matter',{exact:true}).last()).toBeVisible();const root='/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality';await p.screenshot({path:root+'/images/17-ui-created-pending-matter.png',fullPage:true});const text=await p.locator('body').innerText();fs.writeFileSync(root+'/evidence/ui-create-experiment.json',JSON.stringify({url:p.url(),text},null,2));console.log(p.url(),text.slice(-1800));await b.close();})();
```

## final_screens.cjs

```javascript
const {chromium,expect}=require('/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/node_modules/@playwright/test');const fs=require('fs');(async()=>{const b=await chromium.launch({channel:'chrome'});const c=await b.newContext({viewport:{width:1440,height:1000},extraHTTPHeaders:{'X-Member-Id':'MEM-00004'}});await c.addInitScript(()=>localStorage.setItem('precentis.persona','MEM-00004'));const p=await c.newPage();const root='/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/legal-memory-retrieval/docs/experiments/2026-10-26-product-quality';for(const [id,name] of [['MTR-2026-10000','05-matter-overview'],['MTR-2026-10273','18-created-pending-detail']]){await p.goto('http://127.0.0.1:8153/ui/matters/'+id);await expect(p.getByTestId('matter-number')).toBeVisible();await p.evaluate(()=>document.fonts.ready);await p.screenshot({path:root+'/images/'+name+'.png',fullPage:true});fs.writeFileSync(root+'/evidence/'+name+'.txt',await p.locator('body').innerText());}await p.goto('http://127.0.0.1:8153/ui/matters');await p.getByRole('button',{name:'New matter',exact:false}).click();await p.getByTestId('new-matter-more').click();await p.screenshot({path:root+'/images/19-new-matter-expanded.png',fullPage:true});fs.writeFileSync(root+'/evidence/19-new-matter-expanded.txt',await p.locator('body').innerText());await p.keyboard.press('Escape');await p.screenshot({path:root+'/images/01-partner-matters.png',fullPage:true});await b.close();})();
```

## vite-audit.config.mjs

```javascript
import existing from '/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/vite.config.ts';
export default {...existing,cacheDir:'/tmp/precentis-quality-20261026/vite-cache',server:{...existing.server,port:8153,fs:{allow:['/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base']}}};
```

