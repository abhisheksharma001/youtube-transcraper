"""Words ignored when ranking topics."""

# English stopwords
EN_STOPWORDS = {
    "i", "me", "my", "myself", "we", "our", "ours", "ourselves", "you", "your", "yours",
    "yourself", "yourselves", "he", "him", "his", "himself", "she", "her", "hers",
    "herself", "it", "its", "itself", "they", "them", "their", "theirs", "themselves",
    "what", "which", "who", "whom", "this", "that", "these", "those", "am", "is", "are",
    "was", "were", "be", "been", "being", "have", "has", "had", "having", "do", "does",
    "did", "doing", "a", "an", "the", "and", "but", "if", "or", "because", "as", "until",
    "while", "of", "at", "by", "for", "with", "through", "during", "before", "after",
    "above", "below", "up", "down", "in", "out", "on", "off", "over", "under", "again",
    "further", "then", "once", "here", "there", "when", "where", "why", "how", "all",
    "any", "both", "each", "few", "more", "most", "other", "some", "such", "no", "nor",
    "not", "only", "own", "same", "so", "than", "too", "very", "s", "t", "can", "will",
    "just", "don", "should", "now", "to", "from", "like", "also", "get", "go", "one",
    "two", "would", "could", "may", "might", "must", "shall", "know", "think", "see",
    "way", "make", "well", "back", "much", "good", "new", "first", "last", "long",
    "great", "little", "own", "other", "old", "right", "big", "high", "different",
    "small", "large", "next", "early", "young", "important", "few", "public", "bad",
    "same", "able", "yeah", "um", "uh", "oh", "okay", "ok", "lot", "kind", "actually",
    "really", "even", "still", "thing", "things", "guys", "guy", "people", "person",
    "want", "need", "gonna", "wanna", "gonna", "gotta", "cause", "cause", "let", "lets",
    "come", "came", "coming", "say", "said", "saying", "look", "looking", "looked",
    "take", "taking", "took", "taken", "use", "using", "used", "work", "working",
    "worked", "try", "trying", "tried", "give", "giving", "gave", "given", "find",
    "finding", "found", "tell", "telling", "told", "ask", "asking", "asked", "seem",
    "seems", "seemed", "feel", "feeling", "felt", "become", "becoming", "became",
    "leave", "leaving", "left", "put", "putting", "mean", "means", "meant", "keep",
    "keeping", "kept", "let", "letting", "help", "helping", "helped", "show", "showing",
    "showed", "shown", "hear", "hearing", "heard", "play", "playing", "played", "run",
    "running", "ran", "move", "moving", "moved", "live", "living", "lived", "believe",
    "believing", "believed", "bring", "bringing", "brought", "happen", "happening",
    "happened", "stand", "standing", "stood", "lose", "losing", "lost", "pay", "paying",
    "paid", "meet", "meeting", "met", "include", "including", "included", "continue",
    "continuing", "continued", "set", "setting", "learn", "learning", "learned",
    "change", "changing", "changed", "lead", "leading", "led", "understand",
    "understanding", "understood", "watch", "watching", "watched", "follow",
    "following", "followed", "stop", "stopping", "stopped", "create", "creating",
    "created", "speak", "speaking", "spoke", "spoken", "read", "reading", "allow",
    "allowing", "allowed", "add", "adding", "added", "spend", "spending", "spent",
    "grow", "growing", "grew", "grown", "open", "opening", "opened", "walk",
    "walking", "walked", "offer", "offering", "offered", "remember", "remembering",
    "remembered", "love", "loving", "loved", "consider", "considering", "considered",
    "appear", "appearing", "appeared", "buy", "buying", "bought", "wait", "waiting",
    "waited", "serve", "serving", "served", "die", "dying", "died", "send", "sending",
    "sent", "expect", "expecting", "expected", "build", "building", "built", "stay",
    "staying", "stayed", "fall", "falling", "fell", "fallen", "cut", "cutting",
    "reach", "reaching", "reached", "kill", "killing", "killed", "remain",
    "remaining", "remained", "video", "videos", "subscribe", "channel", "youtube",
}

# Hindi stopwords (common)
HI_STOPWORDS = {
    "का", "की", "के", "को", "ने", "से", "में", "पर", "है", "हैं", "था", "थी", "थे",
    "हो", "होगा", "होगी", "होंगे", "कर", "करता", "करती", "करते", "किया", "की",
    "किए", "रहा", "रही", "रहे", "गया", "गई", "गए", "आ", "और", "या", "लेकिन",
    "कि", "जो", "सो", "तो", "वह", "वे", "यह", "ये", "इस", "उस", "जब", "तब",
    "क्यों", "क्या", "कहाँ", "कैसे", "सब", "सभी", "हर", "कुछ", "थोड़ा", "बहुत",
    "ज्यादा", "कम", "अधिक", "अब", "फिर", "बाद", "पहले", "दिन", "साल", "बार",
    "लिए", "तक", "साथ", "बीच", "ऊपर", "नीचे", "आगे", "पीछे", "द्वारा", "हुआ",
    "हुई", "हुए", "जाता", "जाती", "जाते", "आता", "आती", "आते", "लगता", "लगती",
    "लगते", "देता", "देती", "देते", "लेता", "लेती", "लेते", "पाता", "पाती", "पाते",
    "चाहिए", "सकता", "सकती", "सकते", "रहता", "रहती", "रहते", "वाला", "वाली",
    "वाले", "ही", "भी", "ना", "नहीं", "मत", "अगर", "चाहे", "भले", "जैसे",
    "तैसे", "जहाँ", "वहाँ", "कभी", "कहीं", "कोई", "किसी", "अपना", "अपनी",
    "अपने", "मेरा", "मेरी", "मेरे", "तुम्हारा", "तुम्हारी", "तुम्हारे", "हमारा",
    "हमारी", "हमारे", "इन", "उन", "जिन", "जिस", "इसे", "उसे", "इसी", "उसी",
    "इतना", "उतना", "जितना", "ऐसा", "वैसा", "कैसा", "कैसी", "कैसे", "जैसा",
    "तैसा", "वैसी", "वैसे", "ऐसी", "ऐसे", "न", "हां", "हाँ", "शुक्रिया",
    "धन्यवाद", "कृपया", "माफ", "स्वागत", "नमस्ते", "नमस्कार", "अलविदा",
    "फिरमिलेंगे", "ठीक", "हाँजी", "हुजूर", "जी", "जनाब", "महोदय",
    "सबसे", "एक", "हम", "आप", "मैं", "वो", "तुम", "होता", "होती", "होते", "होना", "करना", "करने",
    "क्योंकि", "इसलिए", "मुझे", "मैंने", "हमें", "आपको", "आपके", "उनके", "इसके", "उसके", "इसका", "उसका",
    "उनका", "उन्हें", "उन्होंने", "यहां", "वहां", "कहां", "जहां", "हूं", "हूँ", "तरह", "वही", "यही", "अभी",
}

# Hindi written in Latin letters, plus contractions once apostrophes are removed
HINGLISH_STOPWORDS = set("""
hai hain ho hoga hogi tha thi the ka ki ke ko ne se mein main me mai par pe aur ya lekin toh
to kya kyun kyon kaise kab kahan jo woh wo yeh ye is us iska uska kuch bahut bhi nahi nahin na
haan ji ab phir kar karo karna karte karta raha rahe rahi gaya gayi gaye aap aapko aapke hum
humein mera meri mere apna apni apne wala wali wale ek agar jab tab tak liye sab koi matlab
""".split())
CONTRACTIONS = set("""
dont doesnt didnt cant couldnt wouldnt shouldnt isnt arent wasnt werent hasnt havent hadnt wont
im ive id ill youre youve youd youll hes shes its were weve wed well theyre theyve theyd theyll
thats theres heres whats whos lets aint into about going something someone everything anything
every many around because like
""".split())
STOPWORDS = EN_STOPWORDS | HI_STOPWORDS | HINGLISH_STOPWORDS | CONTRACTIONS
