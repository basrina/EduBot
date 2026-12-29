(() => {
  'use strict';

  const app = document.getElementById('chat-app');
  if (!app) return;

  const stream = document.getElementById('chat-stream');
  const form = document.getElementById('chat-form');
  const input = document.getElementById('chat-input');
  const sendButton = document.getElementById('send-button');
  const micButton = document.getElementById('mic-button');
  const voiceStatus = document.getElementById('voice-status');
  const status = document.getElementById('chat-status');
  const emptyState = document.getElementById('empty-state');
  const departmentSelect = document.getElementById('department-select');
  const yearFilter = document.getElementById('year-filter');
  const languageSelect = document.getElementById('language-select');
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || '';
  let conversationId = app.dataset.conversationId || null;
  let recognition = null;
  let isListening = false;

  function scrollToBottom() {
    stream.scrollTop = stream.scrollHeight;
  }

  function makeElement(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function renderMarkdown(target, markdown) {
    const source = String(markdown || '');
    if (window.marked && window.DOMPurify) {
      target.innerHTML = window.DOMPurify.sanitize(window.marked.parse(source, { breaks: true, gfm: true }));
    } else {
      target.textContent = source;
    }
  }

  function appendMessage(message) {
    const isAssistant = message.role === 'assistant';
    const row = makeElement('article', `message-row ${isAssistant ? 'assistant-row' : 'user-row'}`);
    const avatar = makeElement('div', `message-avatar ${isAssistant ? 'assistant-avatar' : 'user-avatar'}`, isAssistant ? 'E' : 'You');
    const body = makeElement('div', 'message-body');
    const heading = makeElement('div', 'message-heading', isAssistant ? 'EduBot AI' : 'You');
    const bubble = makeElement('div', `message-bubble ${isAssistant ? 'assistant-bubble' : 'user-bubble'}`);
    if (isAssistant) renderMarkdown(bubble, message.content);
    else bubble.textContent = message.content || '';
    body.append(heading, bubble);

    if (isAssistant) {
      const citations = Array.isArray(message.citations) ? message.citations : [];
      if (citations.length) {
        const sourceBox = makeElement('div', 'source-box');
        const sourceTitle = makeElement('div', 'source-heading', 'Sources used');
        sourceBox.append(sourceTitle);
        citations.forEach((citation) => {
          const line = makeElement('div', 'source-line');
          const icon = makeElement('span', 'source-icon', '▤');
          const title = makeElement('span', 'source-name', citation.title || 'College document');
          const metaText = [citation.department, citation.year].filter(Boolean).join(' · ');
          line.append(icon, title);
          if (metaText) line.append(makeElement('span', 'source-meta', metaText));
          sourceBox.append(line);
        });
        body.append(sourceBox);
      }
      if (message.id || message.message_id) {
        const actions = makeElement('div', 'message-actions');
        const report = makeElement('button', 'report-button', '⚑ Report wrong answer');
        report.type = 'button';
        report.dataset.messageId = String(message.id || message.message_id);
        report.dataset.department = message.department || (Array.isArray(message.citations) && message.citations[0]?.department) || 'All';
        report.addEventListener('click', reportMessage);
        actions.append(report);
        body.append(actions);
      }
    }
    if (isAssistant) row.append(avatar, body);
    else row.append(body, avatar);
    stream.append(row);
    scrollToBottom();
    return row;
  }

  function setStatus(text, kind = '') {
    status.textContent = text;
    status.className = `min-h-5 px-2 pt-2 text-xs ${kind === 'error' ? 'text-rose-600' : 'text-slate-500'}`;
  }

  async function sendQuestion(question) {
    const cleanQuestion = String(question || '').trim();
    if (!cleanQuestion) return;
    if (emptyState) emptyState.classList.add('hidden');

    appendMessage({ role: 'user', content: cleanQuestion });
    input.value = '';
    input.style.height = 'auto';
    sendButton.disabled = true;
    sendButton.classList.add('is-loading');
    setStatus('Checking active college notices…');

    try {
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': csrfToken,
        },
        body: JSON.stringify({
          question: cleanQuestion,
          conversation_id: conversationId ? Number(conversationId) : null,
          department: departmentSelect.value,
          year: yearFilter.value.trim(),
          language: languageSelect.value,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not get a response. Please try again.');
      conversationId = String(data.conversation_id);
      app.dataset.conversationId = conversationId;
      const url = new URL(window.location.href);
      url.searchParams.set('conversation', conversationId);
      window.history.replaceState({}, '', url);
      appendMessage({ role: 'assistant', content: data.answer, citations: data.citations, message_id: data.message_id, department: data.department });
      setStatus(data.language === 'Tamil' ? 'தமிழில் பதில் வழங்கப்பட்டது.' : data.language === 'Thanglish' ? 'Thanglish-la reply pannirukkom.' : 'Answer grounded in the currently active knowledge base.');
    } catch (error) {
      setStatus(error.message || 'Something went wrong. Please try again.', 'error');
    } finally {
      sendButton.disabled = false;
      sendButton.classList.remove('is-loading');
      input.focus();
    }
  }

  async function reportMessage(event) {
    const button = event.currentTarget;
    const note = window.prompt('What is wrong with this answer? Add a short note for the admin team (optional).', '');
    if (note === null) return;
    button.disabled = true;
    try {
      const response = await fetch('/api/report', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
        body: JSON.stringify({ message_id: Number(button.dataset.messageId), note, department: button.dataset.department || 'All' }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not submit report.');
      button.textContent = '✓ Report sent';
      setStatus(data.message || 'Thank you for helping improve EduBot.');
    } catch (error) {
      button.disabled = false;
      setStatus(error.message || 'Could not submit report.', 'error');
    }
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    sendQuestion(input.value);
  });

  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
  });

  document.querySelectorAll('.prompt-chip').forEach((button) => {
    button.addEventListener('click', () => {
      input.value = button.textContent.trim();
      form.requestSubmit();
    });
  });

  (Array.isArray(window.EDUBOT_INITIAL_MESSAGES) ? window.EDUBOT_INITIAL_MESSAGES : []).forEach((message) => {
    appendMessage({
      id: message.id,
      role: message.role,
      content: message.content,
      citations: message.citations || [],
    });
  });
  if (window.EDUBOT_INITIAL_MESSAGES?.length && emptyState) emptyState.classList.add('hidden');

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    micButton.disabled = true;
    micButton.title = 'Voice input is not supported in this browser.';
    voiceStatus.textContent = 'Voice unavailable';
  } else {
    recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognition.onstart = () => {
      isListening = true;
      micButton.classList.add('is-listening');
      micButton.textContent = '●';
      voiceStatus.textContent = 'Listening…';
    };
    recognition.onresult = (event) => {
      let transcript = '';
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        transcript += event.results[index][0].transcript;
      }
      input.value = transcript;
      input.dispatchEvent(new Event('input'));
    };
    recognition.onerror = (event) => {
      setStatus(`Voice input error: ${event.error}. You can type your question instead.`, 'error');
    };
    recognition.onend = () => {
      isListening = false;
      micButton.classList.remove('is-listening');
      micButton.textContent = '🎙';
      voiceStatus.textContent = 'Voice input';
    };
    micButton.addEventListener('click', () => {
      if (isListening) {
        recognition.stop();
        return;
      }
      recognition.lang = languageSelect.value === 'Tamil' ? 'ta-IN' : 'en-IN';
      try {
        recognition.start();
      } catch (_error) {
        setStatus('Voice recognition is already starting. Please try again.', 'error');
      }
    });
  }

  scrollToBottom();
})();
