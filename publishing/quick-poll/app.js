(() => {
  const root = document.getElementById('app');
  const newPollLink = document.getElementById('newPollLink');

  function esc(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function currentSlug() {
    const m = window.location.pathname.match(/^\/p\/([a-z0-9]{4,16})\/?$/i);
    return m ? m[1].toLowerCase() : null;
  }

  function renderCreate() {
    newPollLink.hidden = true;
    document.title = 'Quick Poll';

    const state = {
      question: '',
      options: ['', '', ''],
      allowMultiple: false,
      error: '',
      submitting: false,
    };

    function draw() {
      root.innerHTML = `
        <h1>Create a quick poll</h1>
        <p class="sub">Ask one question, share the link, and see results live.</p>
        ${state.error ? `<p class="error" role="alert">${esc(state.error)}</p>` : ''}
        <form id="createForm" class="field" novalidate>
          <div class="field">
            <label class="lbl" for="qInput">Question</label>
            <input id="qInput" type="text" maxlength="200" placeholder="Where should we have team lunch?" value="${esc(state.question)}" required />
          </div>
          <div class="field" style="margin-top: 10px;">
            <label class="lbl">Options</label>
            <div class="options-list" id="optList">
              ${state.options
                .map(
                  (val, i) => `
                <div class="option-row">
                  <input type="text" maxlength="120" data-opt="${i}" placeholder="Option ${i + 1}" value="${esc(val)}" />
                  ${state.options.length > 2 ? `<button type="button" class="icon-btn" data-del="${i}" aria-label="Remove option ${i + 1}">×</button>` : ''}
                </div>`,
                )
                .join('')}
            </div>
          </div>
          <div class="actions">
            <button type="button" class="btn" id="addOpt" ${state.options.length >= 8 ? 'disabled' : ''}>+ Add option</button>
            <label class="check-row">
              <input type="checkbox" id="multiCheck" ${state.allowMultiple ? 'checked' : ''} />
              Allow multiple choices
            </label>
          </div>
          <div class="actions" style="justify-content: flex-end; margin-top: 6px;">
            <button type="submit" class="btn btn-primary" ${state.submitting ? 'disabled' : ''}>
              ${state.submitting ? 'Creating…' : 'Create poll'}
            </button>
          </div>
        </form>
      `;

      const qInput = document.getElementById('qInput');
      qInput.addEventListener('input', (e) => { state.question = e.target.value; });

      root.querySelectorAll('input[data-opt]').forEach((el) => {
        el.addEventListener('input', (e) => {
          state.options[Number(e.target.dataset.opt)] = e.target.value;
        });
      });

      root.querySelectorAll('button[data-del]').forEach((el) => {
        el.addEventListener('click', (e) => {
          state.options.splice(Number(e.target.dataset.del), 1);
          draw();
        });
      });

      document.getElementById('addOpt').addEventListener('click', () => {
        if (state.options.length < 8) {
          state.options.push('');
          draw();
        }
      });

      document.getElementById('multiCheck').addEventListener('change', (e) => {
        state.allowMultiple = e.target.checked;
      });

      document.getElementById('createForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        state.error = '';
        state.submitting = true;
        draw();
        try {
          const res = await fetch('/api/polls', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              question: state.question,
              options: state.options,
              allowMultiple: state.allowMultiple,
            }),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || 'Could not create poll.');
          window.history.pushState({}, '', `/p/${data.slug}`);
          renderPoll(data.slug, data);
        } catch (err) {
          state.error = err.message;
          state.submitting = false;
          draw();
        }
      });
    }

    draw();
  }

  let pollTimer = null;

  async function renderPoll(slug, initialData = null) {
    newPollLink.hidden = false;
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }

    let poll = initialData;
    let error = '';
    let showResults = false;
    let copied = false;

    async function load() {
      const res = await fetch(`/api/polls/${encodeURIComponent(slug)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Poll not found.');
      poll = data;
      document.title = `${poll.question} — Quick Poll`;
    }

    function draw() {
      if (!poll) {
        root.innerHTML = `<h1>Poll not found</h1><p class="muted">${esc(error || 'This poll link does not exist.')}</p><div><a class="btn btn-primary" href="/">Create a poll</a></div>`;
        return;
      }

      const viewingResults = poll.hasVoted || showResults;
      const total = poll.totalVotes || 0;
      const votersLabel = poll.totalVoters === 1 ? '1 vote' : `${poll.totalVoters} votes`;

      let bodyHtml = '';
      if (viewingResults) {
        bodyHtml = `
          <div class="choice-list">
            ${poll.options
              .map((opt) => {
                const pct = total > 0 ? Math.round((opt.votes / total) * 100) : 0;
                const picked = poll.votedOptionIds.includes(opt.id);
                return `
                  <div class="result-row">
                    <div class="result-head">
                      <span class="result-label ${picked ? 'picked' : ''}">${esc(opt.label)}${picked ? ' ✓' : ''}</span>
                      <span class="result-stat">${opt.votes} · ${pct}%</span>
                    </div>
                    <div class="bar-track"><div class="bar-fill ${picked ? 'picked' : ''}" style="width:${pct}%"></div></div>
                  </div>
                `;
              })
              .join('')}
          </div>
          ${!poll.hasVoted ? `<div class="actions"><button type="button" class="btn" id="backToVote">Back to voting</button></div>` : ''}
        `;
      } else {
        const inputType = poll.allowMultiple ? 'checkbox' : 'radio';
        bodyHtml = `
          <form id="voteForm" class="choice-list">
            ${poll.options
              .map(
                (opt) => `
              <label class="choice">
                <input type="${inputType}" name="opt" value="${opt.id}" />
                <span>${esc(opt.label)}</span>
              </label>
            `,
              )
              .join('')}
            <div class="actions">
              <button type="button" class="btn" id="peekResults">See results</button>
              <button type="submit" class="btn btn-accent">Vote</button>
            </div>
          </form>
        `;
      }

      root.innerHTML = `
        <h1>${esc(poll.question)}</h1>
        <p class="sub">${poll.allowMultiple ? 'Pick one or more options' : 'Pick one option'} · ${votersLabel}</p>
        ${error ? `<p class="error" role="alert">${esc(error)}</p>` : ''}
        ${bodyHtml}
        <div class="share-bar">
          <span>Share this poll</span>
          <button type="button" class="btn" id="copyBtn">${copied ? 'Link copied ✓' : 'Copy link'}</button>
        </div>
      `;

      const voteForm = document.getElementById('voteForm');
      if (voteForm) {
        voteForm.addEventListener('submit', async (e) => {
          e.preventDefault();
          const chosen = [...voteForm.querySelectorAll('input[name="opt"]:checked')].map((i) => Number(i.value));
          if (chosen.length === 0) {
            error = 'Select at least one option.';
            draw();
            return;
          }
          error = '';
          try {
            const res = await fetch(`/api/polls/${encodeURIComponent(slug)}/vote`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ optionIds: chosen }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.error || 'Could not submit vote.');
            poll = data;
            draw();
          } catch (err) {
            error = err.message;
            draw();
          }
        });
      }

      const peek = document.getElementById('peekResults');
      if (peek) peek.addEventListener('click', () => { showResults = true; draw(); });

      const back = document.getElementById('backToVote');
      if (back) back.addEventListener('click', () => { showResults = false; draw(); });

      document.getElementById('copyBtn').addEventListener('click', async () => {
        const url = window.location.href;
        let ok = false;
        if (navigator.clipboard && window.isSecureContext) {
          try {
            await navigator.clipboard.writeText(url);
            ok = true;
          } catch {
            ok = false;
          }
        }
        if (!ok) {
          try {
            const ta = document.createElement('textarea');
            ta.value = url;
            ta.setAttribute('readonly', '');
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            ta.setSelectionRange(0, url.length);
            ok = document.execCommand('copy');
            document.body.removeChild(ta);
          } catch {
            ok = false;
          }
        }
        if (ok) {
          copied = true;
          draw();
          setTimeout(() => { copied = false; draw(); }, 2000);
        } else {
          window.prompt('Copy this poll link:', url);
        }
      });
    }

    try {
      if (!poll) await load();
      else document.title = `${poll.question} — Quick Poll`;
      draw();
      pollTimer = setInterval(async () => {
        if (document.hidden) return;
        try {
          if (poll && (poll.hasVoted || showResults)) {
            await load();
            draw();
          }
        } catch {
          /* ignore transient refresh errors */
        }
      }, 5000);
    } catch (err) {
      error = err.message;
      poll = null;
      draw();
    }
  }

  function route() {
    const slug = currentSlug();
    if (slug) renderPoll(slug);
    else renderCreate();
  }

  window.addEventListener('popstate', route);
  route();
})();
