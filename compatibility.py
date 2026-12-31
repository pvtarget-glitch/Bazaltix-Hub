"""Static checks only. Never import code from an upgrade candidate."""
import ast
import json
import re


def version(text):
    if not isinstance(text, str):
        raise ValueError()
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)\.(\d+))?", text)
    if not match:
        raise ValueError()
    major, minor, patch, stage, number = match.groups()
    return int(major), int(minor), int(patch), ("alpha","beta","rc",None).index(stage), int(number or 0)


def literal(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(x, ast.Name) and x.id == name for x in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError()


def manifest(tree):
    fn, = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == "manifest"]
    value, = [s.value for s in fn.body if isinstance(s, ast.Return)]
    if isinstance(value, ast.Dict):
        fields = {ast.literal_eval(k): v for k,v in zip(value.keys,value.values)}
    elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id=="dict" and not value.args:
        fields = {k.arg:k.value for k in value.keywords}
    else:
        raise ValueError()
    data = {}
    for key in ("version","id","spec","api","accepts","publishes"):
        node = fields[key]
        data[key] = literal(tree,"VERSION") if isinstance(node, ast.Name) and node.id=="VERSION" else ast.literal_eval(node)
    for key in ("api","accepts","publishes"):
        if not isinstance(data[key],list) or not all(isinstance(s,str) for s in data[key]):
            raise ValueError()
    return data


def schema(tree, read):
    """Recognize the SQL declarations used by the five SQLite applications."""
    def sql(node):
        if isinstance(node, ast.BinOp) and isinstance(node.op,ast.Add):
            return sql(node.left) + sql(node.right)
        if (isinstance(node, ast.Attribute) and node.attr=="SCHEMA" and
                isinstance(node.value,ast.Name) and node.value.id=="channels"):
            return literal(ast.parse(read("channels.py")),"SCHEMA")
        return ast.literal_eval(node)

    tables = {}
    for call in ast.walk(tree):
        if not (isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and
                call.func.attr=="executescript"):
            continue
        script = sql(call.args[0])
        if re.search(r"\b(?:DROP|ALTER|RENAME)\s+(?:TABLE|COLUMN)\b",script,re.I):
            raise ValueError()
        for table, definition in re.findall(
                r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(\w+)\s*\((.*?)\)\s*;",script,re.I|re.S):
            tables[table] = " ".join(definition.split())
    if not tables:
        raise ValueError()
    return tables


def migrations(text):
    entries = {}
    for line in text.splitlines():
        match = re.fullmatch(r"100644 blob ([0-9a-f]{40,64})\tapps/api/src/database/migrations/(\d{13})-[\w-]+\.ts",line)
        if not match or match[2] in entries:
            raise ValueError()
        entries[match[2]] = (line.split("\t")[1],match[1])
    if not entries:
        raise ValueError()
    return entries


def inspect(pid, head, tip, git):
    result = dict(previous="", candidate="", reason="metadata", additions=0)
    try:
        def read(ref, file):
            return git("show",ref+":"+file)
        if pid=="crm":
            old,new = [json.loads(read(ref,"package.json")) for ref in (head,tip)]
            if old["name"]!="bazaltix-crm" or new["name"]!=old["name"]:
                return result
        else:
            before,after = [ast.parse(read(ref,"main.py")) for ref in (head,tip)]
            old,new = manifest(before),manifest(after)
            if any(d["id"]!=pid or d["spec"]!="1.0" for d in (old,new)):
                return result
        a,b = version(old["version"]),version(new["version"])
        result.update(previous=old["version"],candidate=new["version"])
        if a[0]!=b[0] or b<a:
            return dict(result,reason="version")
        if pid=="crm":
            result["reason"]="migrations"
            existing,target = [migrations(git("ls-tree","-r",ref,"--","apps/api/src/database/migrations"))
                               for ref in (head,tip)]
            if any(k<=max(existing) for k in target.keys()-existing.keys()):
                return result
        else:
            if any(set(old[k])-set(new[k]) for k in ("api","accepts","publishes")):
                return dict(result,reason="api")
            result["reason"]="schema"
            existing = schema(before,lambda file:read(head,file))
            target = schema(after,lambda file:read(tip,file))
        if any(target.get(key)!=value for key,value in existing.items()):
            return result
        return dict(result,reason="",additions=len(target)-len(existing))
    except (ValueError,TypeError,SyntaxError,KeyError,IndexError,RecursionError):
        return result
