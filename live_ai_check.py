"""Small real-provider smoke test. Requires OPENAI_API_KEY and incurs API usage."""
from provider import Provider
from server import CATS

def main():
    p=Provider()
    first="Where can I download the slides?"
    second="How can I get a copy of the presentation deck?"
    category=p.classify(first,CATS)
    vector,_=p.match(first,[])
    _,matches=p.match(second,[(1,first,vector)])
    findings=p.summarize([{"id":1,"body":first,"done":0,"cluster":None,"cat":category},
                          {"id":2,"body":second,"done":0,"cluster":None,"cat":category}])
    assert category=="Resources",category
    assert 1 in matches,matches
    assert findings and all(f["sources"] for f in findings),findings
    print("Live AI smoke passed")

if __name__=="__main__":
    main()
