"""Refresh AI benefit metadata from recorded official source URLs.
No login, registration, redemption, or third-party code execution."""
import argparse, datetime, json, sqlite3
from contextlib import closing
from ai_discovery import Discovery
from public_report import safe

SEED = [
("muse","Muse","Muse","agent","signup","https://muse.ai/","https://muse.ai/business","community_lead"),
("manus","Manus","Manus","agent","free_plan","https://manus.im/","https://help.manus.im/en/articles/11813668-are-there-any-discounts-or-special-offers","official_confirmed"),
("kiro","Kiro","Kiro","coding","free_plan","https://kiro.dev/pricing/","https://kiro.dev/pricing/","official_free_plan"),
("qoder","Qoder","Qoder","coding","invite","https://qoder.com/activities","https://qoder.com/activities","pending_review"),
("copilot","GitHub Copilot","GitHub Copilot","coding","free_plan","https://github.com/features/copilot/plans","https://github.com/features/copilot/plans","official_confirmed"),
("gemini-api","Gemini API","Gemini API","api","free_plan","https://ai.google.dev/gemini-api/docs/pricing","https://ai.google.dev/gemini-api/docs/pricing","official_confirmed"),
("openrouter","OpenRouter","OpenRouter","api","free_model","https://openrouter.ai/openrouter/free","https://openrouter.ai/openrouter/free","official_confirmed"),
("zhipu","智谱","GLM","api","free_model","https://docs.bigmodel.cn/cn/guide/models/free/glm-4.5-flash","https://docs.bigmodel.cn/cn/guide/models/free/glm-4.5-flash","official_confirmed"),
("aliyun-bailian","阿里云百炼","Bailian","cloud","signup","https://help.aliyun.com/zh/model-studio/new-free-quota","https://help.aliyun.com/zh/model-studio/new-free-quota","official_confirmed"),
("volcengine-ark","火山方舟","Volcengine Ark","cloud","signup","https://console.volcengine.com/ark/region%3Acn-beijing/docs/free-inference-quota","https://console.volcengine.com/ark/region%3Acn-beijing/docs/free-inference-quota","official_confirmed"),
("siliconflow","硅基流动","SiliconFlow","api","free_model","https://docs.siliconflow.cn/docs/userguide/faqs/rate-limit-and-upgradation","https://docs.siliconflow.cn/docs/userguide/faqs/rate-limit-and-upgradation","official_confirmed"),
("groq","Groq","GroqCloud","api","free_plan","https://console.groq.com/docs/rate-limits","https://console.groq.com/docs/rate-limits","official_confirmed"),
("workers-ai","Cloudflare Workers AI","Workers AI","api","free_plan","https://developers.cloudflare.com/workers-ai/platform/pricing/","https://developers.cloudflare.com/workers-ai/platform/pricing/","official_confirmed"),
("colab","Google Colab","Google Colab","gpu","free_plan","https://colab.research.google.com/","https://research.google.com/colaboratory/faq.html","official_free_plan"),
("hf-zerogpu","Hugging Face ZeroGPU","Hugging Face","gpu","free_plan","https://huggingface.co/spaces/enzostvs/zero-gpu-spaces","https://huggingface.co/docs/hub/spaces-zerogpu","official_confirmed"),
("modal","Modal","Modal","gpu","free_plan","https://modal.com/signup","https://modal.com/pricing","official_confirmed"),
("lightning","Lightning AI","Lightning AI","gpu","signup","https://code.lightning.ai/pricing/","https://code.lightning.ai/pricing/","pending_review"),
("v0","v0","v0","coding","free_plan","https://v0.app/pricing","https://v0.app/pricing","official_confirmed"),
("bolt","Bolt","Bolt.new","coding","free_plan","https://bolt.new/pricing","https://bolt.new/pricing","official_confirmed"),
("lovable","Lovable","Lovable","coding","free_plan","https://lovable.dev/pricing","https://lovable.dev/pricing","official_confirmed"),
("leonardo","Leonardo AI","Leonardo.Ai","image_video","free_plan","https://leonardo.ai/text-to-video","https://leonardo.ai/text-to-video","official_confirmed"),
("runway","Runway","Runway","image_video","signup","https://runwayml.com/","https://help.runwayml.com/hc/en-us/articles/50404627334547-Free-plan-details","official_confirmed"),
("suno","Suno","Suno","image_video","free_plan","https://suno.com/pricing","https://suno.com/pricing","official_confirmed"),
("gamma","Gamma","Gamma","agent","invite","https://gamma.app/","https://help.gamma.app/en/articles/7834324-how-do-credits-work-in-gamma","official_confirmed"),
("aws","AWS","Amazon Web Services","cloud","signup","https://aws.amazon.com/free/","https://aws.amazon.com/free/","official_confirmed"),
("google-cloud","Google Cloud","Google Cloud","cloud","signup","https://cloud.google.com/free","https://cloud.google.com/free","official_confirmed"),
("azure-student","Azure 学生版","Azure for Students","cloud","student","https://azure.microsoft.com/free/students/","https://learn.microsoft.com/azure/education-hub/find-ids","official_confirmed"),
]

from pathlib import Path
import re
from html import unescape
from urllib.parse import urlsplit,urljoin
from movie_http import Client,canonical

def refresh(db,client=None,hits=()):
    client=client or Client(budget=60,timeout=6,retries=1)
    now=datetime.datetime.now(datetime.timezone.utc).isoformat()
    with closing(sqlite3.connect(db)) as con:
        return _refresh(con,client,now,hits)


def _refresh(con,client,now,hits):
    con.row_factory=sqlite3.Row
    con.executescript((Path(__file__).resolve().parents[1]/'migrations/0009_ai_benefits.sql').read_text(encoding='utf8'))
    con.executescript((Path(__file__).resolve().parents[1]/'migrations/0013_ai_history.sql').read_text(encoding='utf8'))
    stats={'expired':0,'verified':0}
    for row in con.execute("select * from ai_benefits where archived_at is null and julianday(expires_at)<julianday('now')").fetchall():
        con.execute('insert into ai_history values(?,?,?)',(row['id'],now,json.dumps(dict(row))))
        stats['expired']+=1
        con.execute("update ai_benefits set archived_at=?,status='expired' where id=?",(now,row['id']))
    con.commit()
    discovery=Discovery(con,client,now,SEED)
    discovery.run(hits)
    for ident,name,en,cat,kind,official,rules,status in sorted(SEED,key=lambda x:con.execute(
            "select coalesce(max(day),'') from ai_audit where id=? or id in (select id from ai_benefits where official_url=?)",(x[0],x[5])).fetchone()[0]):
        if client.used>=client.budget:break
        row=con.execute("select * from ai_benefits where id=? or official_url=? order by id=? desc limit 1",(ident,official,ident)).fetchone()
        if row:
            ident=row['id']
            if row['archived_at']:continue
        if con.execute("select 1 from ai_audit where id=? and day=?",(ident,now[:10])).fetchone():continue
        outcome='unconfirmed'
        try:
            if rules in discovery.seen:
                continue
            discovery.seen.add(rules)
            client.validators={}
            reply=discovery.get(rules)
            if reply.info.get('http')!=200 or reply.info.get('error') or reply.url.rstrip('/')!=rules.rstrip('/'):
                discovery.failures[str(reply.info.get('error') or reply.info.get('http') or 'empty')]+=1
                outcome='unavailable'
            else:
                discovery.stats['bodies']+=1
                discovery.source_counts['seed']+=1
                discovery.extract(rules,reply.body,'seed')
                html=re.sub(r'(?is)<(script|style)\b.*?</\1>',' ',reply.body)
                text=' '.join(unescape(re.sub('<[^>]+>',' ',html)).split())
                for link in re.findall(r"""(?i)href=["']([^"'?# ]+)["']""",html)[:250]:
                    try: target=canonical(urljoin(rules,link))
                    except ValueError:continue
                    if urlsplit(target).netloc==urlsplit(rules).netloc and re.fullmatch(r'/(?:[a-z-]+/)*(?:pricing|free|free-tier|credits|promotions)/?',urlsplit(target).path):
                        con.execute('insert or ignore into ai_leads values(?,?)',(ident,target))
                brand=any(x.lower() in text.lower() for x in (name,en) if len(x)>2)
                matches=re.search(r'(?i)\bfree (?:plan|tier)\b|免费套餐',text)
                if status.startswith('official') and kind=='free_plan' and brand and matches and not re.search(r'(?i)discontinued|no longer available|已下线',text):
                    if row and row['status'] in ('official_free_plan','official_confirmed','pending_review') and not row['quota_value'] and not row['expires_at']:
                        if row['status']!='official_free_plan' or row['source_url']!=rules:
                            con.execute('insert into ai_history values(?,?,?)',(ident,now,json.dumps(dict(row))))
                        con.execute("update ai_benefits set checked_at=?,status='official_free_plan',source_url=?,source_type='official' where id=?",(now,rules,ident))
                        outcome='verified'
                    elif not row:
                        outcome='verified'
        except Exception as exc:
            outcome=type(exc).__name__
        if not row:
            st='official_free_plan' if outcome=='verified' else ('community_lead' if status=='community_lead' else 'pending_review')
            con.execute("""insert into ai_benefits(id,platform_name,display_name,english_name,category,benefit_type,region_scope,official_url,rules_url,description,status,confidence,source_url,source_type,checked_at)
            values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(ident,name,name,en,cat,kind,'unknown',official,rules,'额度和资格以官方规则为准。',st,'medium' if outcome=='verified' else 'low',rules,'community' if st=='community_lead' else 'official',now))
        con.execute('insert into ai_audit values(?,?,?)',(ident,now[:10],outcome))
        discovery.settle()
        stats[outcome]=stats.get(outcome,0)+1
    stats['leads']=con.execute('select count(*) from ai_leads').fetchone()[0]
    discovery.stats['non_seed_issuers']=len(discovery.issuers)
    stats.update(discovery=dict(discovery.stats),types=dict(discovery.types),channels=dict(discovery.source_counts),
                 failures=dict(discovery.failures),requests=client.used,queue=dict(con.execute('select state,count(*) from ai_queue group by state')))
    return safe(stats)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',required=True)
    parser.add_argument('--report',default='.wrangler/ai-summary.json')
    parser.add_argument('--index',type=Path,help='Local public search results JSON (title and url only)')
    args=parser.parse_args()
    report=Path(args.report)
    report.parent.mkdir(parents=True,exist_ok=True)
    result=refresh(args.db,hits=json.loads(args.index.read_text(encoding="utf8")) if args.index else ())
    report.write_text(json.dumps(result),encoding='utf8')
    print(json.dumps(result))
