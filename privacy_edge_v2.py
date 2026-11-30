import json, math, re, os, sys
sys.path.insert(0, '/data/data/com.termux/files/home/downloads/meshledger')
from meshledger import MeshLedger
MODEL_FILE = "/data/data/com.termux/files/home/downloads/meshledger/edge_model.json"
def tokens(s): return re.findall(r"[a-z]+", s.lower())
class EdgeModel:
    def __init__(self):
        self.word_counts = {}
        self.label_counts = {}
        self.vocab = set()
        if os.path.exists(MODEL_FILE):
            d = json.load(open(MODEL_FILE))
            self.word_counts, self.label_counts, self.vocab = d["wc"], d["lc"], set(d["vocab"])
    def train(self, text, label):
        self.label_counts[label] = self.label_counts.get(label, 0) + 1
        self.word_counts.setdefault(label, {})
        for w in tokens(text):
            self.vocab.add(w)
            self.word_counts[label][w] = self.word_counts[label].get(w, 0) + 1
        self.save()
    def save(self):
        json.dump({"wc": self.word_counts, "lc": self.label_counts, "vocab": list(self.vocab)}, open(MODEL_FILE, "w"))
    def predict(self, text):
        total = sum(self.label_counts.values()) or 1
        logps = {}
        for label, lc in self.label_counts.items():
            logp = math.log(lc / total)
            denom = sum(self.word_counts[label].values()) + len(self.vocab) + 1
            for w in tokens(text):
                c = self.word_counts.get(label, {}).get(w, 0)
                logp += math.log((c + 1) / denom)
            logps[label] = logp
        if not logps:
            return {"intent": None, "score": 0, "ran_locally": True, "cloud_calls": 0, "model": "naive_bayes_on_device"}
        m = max(logps.values())
        exps = {k: math.exp(v - m) for k, v in logps.items()}
        s = sum(exps.values())
        best = max(logps, key=logps.get)
        return {"intent": best, "score": round(exps[best]/s, 4), "ran_locally": True, "cloud_calls": 0, "model": "naive_bayes_on_device", "all_scores": {k: round(v/s, 4) for k, v in exps.items()}}
if __name__ == "__main__":
    m = EdgeModel()
    print(m.predict('transfer to shop in sangre grande'))
    print(m.predict('pay vendor now urgent'))
    print(m.predict('tell me weather'))
