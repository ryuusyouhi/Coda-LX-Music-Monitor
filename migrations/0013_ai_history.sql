create table if not exists ai_audit(id text,day text,outcome text,primary key(id,day));
    create table if not exists ai_history(id text,stamp text,snapshot text);
    create table if not exists ai_leads(platform text,url text primary key);
