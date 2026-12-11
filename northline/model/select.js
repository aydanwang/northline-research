// Executed by the system JavaScript for Automation interpreter on macOS.
ObjC.import("NaturalLanguage");

function dot(a, b) {
    return a.reduce((sum, value, i) => sum + value * b[i], 0);
}

function unitVector(model, text) {
    const values = ObjC.deepUnwrap(model.vectorForString(text));
    if (!Array.isArray(values) || values.length !== 512 || !values.every(Number.isFinite)) {
        throw new Error("Missing or malformed sentence vector.");
    }
    const norm = Math.sqrt(dot(values, values));
    if (!Number.isFinite(norm) || norm === 0) {
        throw new Error("Invalid sentence vector norm.");
    }
    return values.map(value => value / norm);
}

function run() {
    const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
    const request = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding)));
    const model = $.NLEmbedding.sentenceEmbeddingForLanguageRevision("en", 1);
    if (Number(model.revision) !== 1 || Number(model.dimension) !== 512) {
        throw new Error("Requested English sentence embedding is unavailable.");
    }
    const facts = Object.entries(request.facts).map(([id, text]) => [id, unitVector(model, text)]);
    const selected = {};
    for (const [id, summary] of Object.entries(request.teachings)) {
        const query = unitVector(model, summary);
        const ranked = facts.map(([key, vector]) => ({key, score: dot(query, vector)}));
        ranked.sort((a, b) => b.score - a.score || Number(a.key.slice(1)) - Number(b.key.slice(1)));
        const near = ranked.filter(row => row.score >= 0.25 && ranked[0].score - row.score <= 0.04);
        if (near.length) {
            selected[id] = near.slice(0, request.limit).map(row => row.key);
        }
    }
    return JSON.stringify(selected);
}
