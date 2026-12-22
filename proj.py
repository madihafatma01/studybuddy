import os
import json
import time
import streamlit as st
from pypdf import PdfReader
from google import genai
from google.genai import types

# ------------------------------------------------------------------
# SETTINGS
# ------------------------------------------------------------------
MODELS = [os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"), "gemini-3.1-flash-lite"]
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

def generate(contents, config):
    """Retries when Google is busy, then tries the backup model."""
    last_error = None
    for model in MODELS:
        for attempt in range(3):
            try:
                return client.models.generate_content(model=model, contents=contents, config=config)
            except Exception as e:
                last_error = e
                msg = str(e)
                if "503" in msg or "UNAVAILABLE" in msg or "429" in msg:
                    time.sleep(2 * (attempt + 1))
                    continue
                break
    raise last_error

st.set_page_config(page_title="StudyBuddy", page_icon="📚", layout="wide")
st.title("📚 StudyBuddy")


# ------------------------------------------------------------------
# HELPER FUNCTIONS
# ------------------------------------------------------------------
def read_pdf(file):
    """PDF ke har page ka text nikalta hai -> [(page_no, text), ...]"""
    reader = PdfReader(file)
    pages = []
    for number, page in enumerate(reader.pages, start=1):
        pages.append((number, page.extract_text() or ""))
    return pages


def build_context(pages, limit=600_000):
    """Poore PDF ko ek text mein jodta hai, har page ke aage [Page N] likhkar."""
    text = ""
    for number, content in pages:
        text += f"\n[Page {number}]\n{content}\n"
    return text[:limit]


def ask_ai(prompt, system, as_json=False):
    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json" if as_json else None,
    )
    response = generate(prompt, config)
    return json.loads(response.text) if as_json else response.text


def ask_json(prompt, system):
    """AI se JSON maangta hai. Error aaye to screen par dikha deta hai."""
    try:
        return ask_ai(prompt, system, as_json=True)
    except Exception as e:
        st.error(f"AI se jawab nahi aaya, dobara try karo. Error: {e}")
        return None


def search_pages(pages, word):
    """Kisi word/topic ko saare pages mein dhundta hai."""
    word = word.lower().strip()
    results = []
    for number, content in pages:
        low = content.lower()
        count = low.count(word)
        if count:
            i = low.find(word)
            snippet = content[max(0, i - 80): i + 140].replace("\n", " ")
            results.append((number, count, snippet))
    return results


def mindmap_dot(data):
    """JSON se Graphviz mind map banata hai."""
    def label(text):
        return str(text).replace('"', "'")

    lines = [
        "digraph G {",
        "rankdir=LR;",
        'node [shape=box, style="rounded,filled", fillcolor="#E8F0FE", fontname="Helvetica"];',
        f'n0 [label="{label(data["center"])}", fillcolor="#FFD966", fontsize=18];',
    ]
    counter = 1
    for branch in data["branches"]:
        b_id = f"n{counter}"
        counter += 1
        lines.append(f'{b_id} [label="{label(branch["name"])}", fillcolor="#B6D7A8"];')
        lines.append(f"n0 -> {b_id};")
        for child in branch.get("children", []):
            c_id = f"n{counter}"
            counter += 1
            lines.append(f'{c_id} [label="{label(child)}"];')
            lines.append(f"{b_id} -> {c_id};")
    lines.append("}")
    return "\n".join(lines)


# ------------------------------------------------------------------
# SESSION STATE (app ki yaaddaasht)
# ------------------------------------------------------------------
defaults = {
    "file_name": None,
    "pages": [],
    "topics": None,
    "quiz": None,
    "quiz_done": False,
    "mindmap": None,
    "chat": [],
}
for key, value in defaults.items():
    st.session_state.setdefault(key, value)


# ------------------------------------------------------------------
# SIDEBAR: PDF UPLOAD
# ------------------------------------------------------------------
with st.sidebar:
    st.header("📄 Apna PDF daalo")
    uploaded = st.file_uploader("PDF chuno", type="pdf")

if uploaded and uploaded.name != st.session_state.file_name:
    # naya PDF aaya to purana sab saaf karo
    for k in list(st.session_state.keys()):
        if k.startswith(("chk_", "q_")):
            del st.session_state[k]
    st.session_state.update(
        file_name=uploaded.name,
        pages=read_pdf(uploaded),
        topics=None,
        quiz=None,
        quiz_done=False,
        mindmap=None,
        chat=[],
    )

if not st.session_state.pages:
    st.info("👈 Left side mein apna study PDF upload karo, phir saari cheezein yahan khul jayengi.")
    st.stop()

pages = st.session_state.pages
context = build_context(pages)

if len(context.strip()) < 200:
    st.warning(
        "Is PDF mein text nahi mila. Shayad yeh scanned (photo wala) PDF hai. "
        "Text wala PDF try karo."
    )
    st.stop()

with st.sidebar:
    st.success(f"✅ {st.session_state.file_name}")
    st.caption(f"Total pages: {len(pages)}")

SYSTEM = (
    "You are StudyBuddy, a friendly learning assistant for college students. "
    "Explain in very simple English or Hinglish, with small examples. "
    "Use ONLY the PDF content given below. Page numbers are marked as [Page N]. "
    "Always mention the page number when you can.\n\nPDF CONTENT:\n" + context
)

tab_ask, tab_topics, tab_revise, tab_quiz, tab_map = st.tabs(
    ["💬 Sawal poochho", "📑 Topics & Page No.", "✅ Revision list", "📝 Quiz", "🧠 Mind map"]
)


# ------------------------------------------------------------------
# TAB 1: PDF SE SAWAL POOCHHO
# ------------------------------------------------------------------
with tab_ask:
    st.subheader("PDF se koi bhi sawal poochho")
    for m in st.session_state.chat:
        with st.chat_message(m["role"]):
            st.write(m["content"])

    question = st.chat_input("Jaise: Is chapter ka main idea kya hai?")
    if question:
        st.session_state.chat.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.write(question)

        history = [
            types.Content(
                role="user" if m["role"] == "user" else "model",
                parts=[types.Part(text=m["content"])],
            )
            for m in st.session_state.chat
        ]
        try:
            response = generate(history, types.GenerateContentConfig(system_instruction=SYSTEM))
            answer = response.text
        except Exception as e:
            answer = f"Error aaya: {e}"

        st.session_state.chat.append({"role": "assistant", "content": answer})
        with st.chat_message("assistant"):
            st.write(answer)


# ------------------------------------------------------------------
# TAB 2: TOPICS AUR PAGE NUMBER
# ------------------------------------------------------------------
with tab_topics:
    st.subheader("Topic ka page number dhundo")
    word = st.text_input("Topic ka naam likho", placeholder="jaise: Ohm's law")
    if word:
        found = search_pages(pages, word)
        if found:
            st.success(f"'{word}' in pages par mila: " + ", ".join(str(p[0]) for p in found))
            for number, count, snippet in found[:10]:
                st.markdown(f"**Page {number}** ({count} baar): ...{snippet}...")
        else:
            st.warning("Yeh word kisi page par nahi mila. Spelling check karo ya chhota word try karo.")

    st.divider()
    st.subheader("PDF ke saare topics")
    if st.button("🔍 Saare topics nikalo"):
        with st.spinner("Topics dhundh raha hoon..."):
            prompt = (
                "List all important topics and subtopics of this PDF in order. "
                "Return ONLY a JSON list. Each item must be: "
                '{"topic": "name", "page": 5, "summary": "one simple line"}. '
                "'page' is the page number where the topic starts, as marked [Page N]."
            )
            result = ask_json(prompt, SYSTEM)
            if result:
                st.session_state.topics = result
                for k in list(st.session_state.keys()):
                    if k.startswith("chk_"):
                        del st.session_state[k]

    if st.session_state.topics:
        st.dataframe(
            [
                {"Topic": t["topic"], "Page": t["page"], "Summary": t["summary"]}
                for t in st.session_state.topics
            ],
            use_container_width=True,
        )


# ------------------------------------------------------------------
# TAB 3: REVISION TICK LIST
# ------------------------------------------------------------------
with tab_revise:
    st.subheader("Revision checklist")
    if not st.session_state.topics:
        st.info("Pehle 'Topics & Page No.' tab mein 'Saare topics nikalo' dabao.")
    else:
        topics = st.session_state.topics
        done = 0
        for i, t in enumerate(topics):
            ticked = st.checkbox(f"{t['topic']}  (Page {t['page']})", key=f"chk_{i}")
            if ticked:
                done += 1
        st.progress(done / len(topics))
        st.write(f"**{done} / {len(topics)} topics revise ho gaye**")
        if done == len(topics):
            st.balloons()


# ------------------------------------------------------------------
# TAB 4: QUIZ
# ------------------------------------------------------------------
with tab_quiz:
    st.subheader("PDF se quiz banao")
    col1, col2 = st.columns(2)
    with col1:
        num = st.slider("Kitne sawal?", 3, 15, 5)
    with col2:
        quiz_topic = st.text_input("Kisi topic ka quiz? (khaali chhodo = poora PDF)")

    if st.button("📝 Quiz banao"):
        with st.spinner("Quiz ban raha hai..."):
            scope = f"about the topic '{quiz_topic}'" if quiz_topic else "covering the whole PDF"
            prompt = (
                f"Create {num} multiple choice questions {scope}. Return ONLY a JSON list. "
                'Each item: {"question": "...", "options": ["A","B","C","D"], '
                '"answer": 0, "explanation": "short simple reason", "page": 5}. '
                "'answer' is the index (0 to 3) of the correct option. "
                "'page' is the page number where the answer is found."
            )
            result = ask_json(prompt, SYSTEM)
            if result:
                for k in list(st.session_state.keys()):
                    if k.startswith("q_"):
                        del st.session_state[k]
                st.session_state.quiz = result
                st.session_state.quiz_done = False

    if st.session_state.quiz:
        quiz = st.session_state.quiz
        for i, q in enumerate(quiz):
            st.markdown(f"**Q{i + 1}. {q['question']}**")
            st.radio(
                "Jawab chuno",
                q["options"],
                index=None,
                key=f"q_{i}",
                label_visibility="collapsed",
            )
            if st.session_state.quiz_done:
                chosen = st.session_state.get(f"q_{i}")
                correct = q["options"][int(q["answer"])]
                if chosen == correct:
                    st.success("Sahi ✅")
                else:
                    st.error(f"Galat ❌  Sahi jawab: {correct}")
                st.caption(f"{q['explanation']} (Page {q['page']})")

        if st.button("✔️ Answers check karo"):
            st.session_state.quiz_done = True
            st.rerun()

        if st.session_state.quiz_done:
            score = sum(
                1
                for i, q in enumerate(quiz)
                if st.session_state.get(f"q_{i}") == q["options"][int(q["answer"])]
            )
            st.subheader(f"Tumhara score: {score} / {len(quiz)}")


# ------------------------------------------------------------------
# TAB 5: MIND MAP
# ------------------------------------------------------------------
with tab_map:
    st.subheader("Poore PDF ka mind map")
    if st.button("🧠 Mind map banao"):
        with st.spinner("Mind map ban raha hai..."):
            prompt = (
                "Make a mind map of this whole PDF. Return ONLY JSON like: "
                '{"center": "PDF main title", "branches": '
                '[{"name": "Main topic", "children": ["subtopic 1", "subtopic 2"]}]}. '
                "Use at most 8 branches and 5 children per branch. Keep every label short (max 5 words)."
            )
            result = ask_json(prompt, SYSTEM)
            if result:
                st.session_state.mindmap = result

    if st.session_state.mindmap:
        try:
            st.graphviz_chart(mindmap_dot(st.session_state.mindmap), use_container_width=True)
        except Exception as e:
            st.error(f"Mind map dikhane mein error: {e}")
