"""HTML and browser clipboard behavior for the duplicate-email notice."""
import html
import json

import streamlit.components.v1 as components


def show_duplicate_email_notice(
    message_template,
    email,
    cancel_hint,
    copied_message,
    copy_hint
):
    before, after = message_template.split("{email}", 1)

    safe_email = html.escape(str(email))
    safe_before = html.escape(before)
    safe_after = html.escape(after)
    safe_copy_hint = html.escape(copy_hint)

    js_email = json.dumps(str(email))
    js_copied = json.dumps(copied_message)

    html_content = f"""
    <div style="
        background-color: #fff3cd;
        border: 1px solid #ffe69c;
        border-radius: 0.5rem;
        padding: 0.9rem 1rem;
        font-family: 'Source Sans Pro', sans-serif;
        font-size: 16px;
        color: #664d03;
        line-height: 1.5;
    ">
        <div style="margin-bottom: 0.4rem;">
            <span style="font-weight: 700;">⚠️</span>
            {safe_before}<span
                id="email-link"
                title="{safe_copy_hint}"
                style="
                    color: #0d6efd;
                    text-decoration: underline;
                    cursor: pointer;
                    font-weight: 600;
                "
            >{safe_email}</span>{safe_after}<span
                id="copy-feedback"
                style="
                    display: none;
                    margin-left: 8px;
                    color: #198754;
                    font-weight: 600;
                    font-size: 14px;
                "
            ></span>
        </div>
        <div style="font-style: italic; opacity: 0.75; font-size: 14px;">{safe_copy_hint}</div>
    </div>
    <script>
        const emailValue = {js_email};
        const copiedText = {js_copied};

        function copyToClipboard(text) {{
            if (navigator.clipboard && window.isSecureContext) {{
                return navigator.clipboard.writeText(text);
            }} else {{
                const ta = document.createElement('textarea');
                ta.value = text;
                ta.style.position = 'fixed';
                ta.style.opacity = '0';
                document.body.appendChild(ta);
                ta.select();
                try {{ document.execCommand('copy'); }} catch (e) {{}}
                document.body.removeChild(ta);
                return Promise.resolve();
            }}
        }}

        document.getElementById('email-link').addEventListener('click', async function() {{
            try {{
                await copyToClipboard(emailValue);
            }} catch (e) {{}}

            const fb = document.getElementById('copy-feedback');
            fb.textContent = copiedText;
            fb.style.display = 'inline-block';
            setTimeout(function() {{ fb.style.display = 'none'; }}, 2000);
        }});
    </script>
    """

    components.html(html_content, height=110)
