(() => {
  const page = /\/(\d+)_(fill|scratch)\.html$/.exec(location.pathname);
  if (!page) return;

  const [, number, format] = page;
  const {
    previous,
    alternate,
    next,
    noSectionLinks,
    graderUrl = 'http://127.0.0.1:18765/api/grade',
    askUrl = 'http://127.0.0.1:18765/api/ask',
    proficiencyUrl = 'http://127.0.0.1:18765/api/update-proficiency',
    exerciseUrl = 'http://127.0.0.1:18765/api/exercise',
  } = document.currentScript.dataset;
  const otherFormat = format === 'fill' ? 'scratch' : 'fill';
  const formatLabel = { fill: '穴埋め用', scratch: '一から書く用' };

  const host = document.createElement('exercise-navigation');
  const root = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  style.textContent = `
    :host { display: block; margin-block-end: 1rem; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }
    nav { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem .85rem; }
    nav + nav { margin-block-start: .25rem; }
    a { display: inline-block; padding-block: .25rem; }
    .grade-btn {
      margin-inline-start: .25rem;
      padding: .3rem .75rem;
      border: 1px solid #2563eb;
      border-radius: 6px;
      background: #2563eb;
      color: #fff;
      font: inherit;
      font-size: .875rem;
      font-weight: 600;
      cursor: pointer;
    }
    .grade-btn:hover:not(:disabled) { background: #1d4ed8; }
    .grade-btn:disabled { opacity: .6; cursor: wait; }
    .grade-toggle-btn {
      padding: .3rem .65rem;
      border: 1px solid #9ca3af;
      border-radius: 6px;
      background: #fff;
      color: #374151;
      font: inherit;
      font-size: .85rem;
      cursor: pointer;
    }
    .grade-toggle-btn:hover { background: #f3f4f6; }
    .grade-toggle-btn[hidden] { display: none; }
    .problem-btn {
      padding: .3rem .65rem;
      border: 1px solid #6b7280;
      border-radius: 6px;
      background: #fff;
      color: #1f2937;
      font: inherit;
      font-size: .85rem;
      font-weight: 600;
      cursor: pointer;
    }
    .problem-btn:hover { background: #f3f4f6; }
    .preview-link {
      padding: .25rem .6rem;
      border: 1px solid #0284c7;
      border-radius: 6px;
      color: #0369a1;
      text-decoration: none;
      font-size: .85rem;
      font-weight: 600;
    }
    .preview-link:hover { background: #e0f2fe; }
    .preview-link[hidden] { display: none; }
    .problem-panel {
      margin-block-start: .75rem;
      padding: .9rem 1rem;
      border: 1px solid #cbd5e1;
      border-radius: 8px;
      background: #f8fafc;
      color: #111827;
      font-size: .9rem;
      line-height: 1.65;
      max-height: 420px;
      overflow-y: auto;
    }
    .problem-panel[hidden] { display: none; }
    .problem-panel h1, .problem-panel h2, .problem-panel h3 {
      margin: .75rem 0 .35rem;
      line-height: 1.35;
      color: #0f172a;
    }
    .problem-panel h1 { font-size: 1.1rem; }
    .problem-panel h2 { font-size: 1rem; border-bottom: 1px solid #e2e8f0; padding-bottom: .15rem; }
    .problem-panel h3 { font-size: .93rem; }
    .problem-panel p { margin: .35rem 0; }
    .problem-panel ul { margin: .25rem 0 .5rem; padding-inline-start: 1.35rem; }
    .problem-panel li { margin-block: .15rem; }
    .problem-panel code {
      padding: .1rem .3rem;
      border-radius: 4px;
      background: #e2e8f0;
      font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
      font-size: .85em;
    }
    .grade-attempt {
      margin-inline-start: .5rem;
      padding: .1rem .45rem;
      border-radius: 4px;
      background: #e5e7eb;
      color: #374151;
      font-size: .8rem;
      font-weight: 600;
    }
    .ask-btn {
      padding: .3rem .75rem;
      border: 1px solid #059669;
      border-radius: 6px;
      background: #059669;
      color: #fff;
      font: inherit;
      font-size: .875rem;
      font-weight: 600;
      cursor: pointer;
    }
    .ask-btn:hover { background: #047857; }
    .ask-panel {
      margin-block-start: .75rem;
      padding: .9rem 1rem;
      border: 1px solid #a7f3d0;
      border-radius: 8px;
      background: #f0fdf4;
      color: #111827;
      font-size: .92rem;
      line-height: 1.6;
    }
    .ask-panel[hidden] { display: none; }
    .ask-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: .5rem;
      margin-block-end: .5rem;
    }
    .ask-title { font-weight: 700; color: #065f46; }
    .ask-actions { display: flex; gap: .4rem; }
    .ask-log {
      display: flex;
      flex-direction: column;
      gap: .6rem;
      max-height: 320px;
      overflow-y: auto;
      margin-block-end: .75rem;
    }
    .ask-empty { margin: 0; color: #4b5563; font-size: .88rem; }
    .ask-msg {
      padding: .6rem .75rem;
      border-radius: 6px;
      white-space: pre-wrap;
    }
    .ask-msg.user {
      background: #dbeafe;
      color: #1e3a8a;
      align-self: flex-end;
      max-width: 85%;
    }
    .ask-msg.assistant {
      background: #fff;
      border: 1px solid #d1d5db;
      color: #111827;
    }
    .ask-msg.error {
      background: #fee2e2;
      color: #991b1b;
    }
    .ask-form {
      display: flex;
      gap: .5rem;
      align-items: flex-end;
    }
    .ask-input {
      flex: 1;
      min-height: 2.4rem;
      max-height: 120px;
      padding: .45rem .6rem;
      border: 1px solid #9ca3af;
      border-radius: 6px;
      font: inherit;
      resize: vertical;
    }
    .ask-send {
      padding: .45rem .9rem;
      border: 1px solid #059669;
      border-radius: 6px;
      background: #059669;
      color: #fff;
      font: inherit;
      font-weight: 600;
      cursor: pointer;
    }
    .ask-send:hover:not(:disabled) { background: #047857; }
    .ask-send:disabled { opacity: .6; cursor: wait; }
    .grade-panel {
      margin-block-start: .75rem;
      padding: .9rem 1rem;
      border: 1px solid #d1d5db;
      border-radius: 8px;
      background: #f9fafb;
      color: #111827;
      font-size: .92rem;
      line-height: 1.6;
    }
    .grade-panel[hidden] { display: none; }
    .grade-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: .75rem;
      margin-block-end: .5rem;
    }
    .grade-status {
      display: inline-block;
      padding: .2rem .65rem;
      border-radius: 999px;
      font-weight: 700;
      font-size: .95rem;
    }
    .grade-status.all-correct { background: #dcfce7; color: #166534; }
    .grade-status.partial { background: #fef3c7; color: #92400e; }
    .grade-status.all-wrong { background: #fee2e2; color: #991b1b; }
    .grade-status.neutral { background: #e5e7eb; color: #374151; }
    .grade-status.error { background: #fee2e2; color: #991b1b; }
    .grade-time { margin-inline-start: .5rem; font-size: .8rem; color: #6b7280; }
    .grade-close {
      padding: .2rem .55rem;
      border: 1px solid #d1d5db;
      border-radius: 4px;
      background: #fff;
      color: #374151;
      font: inherit;
      font-size: .8rem;
      cursor: pointer;
    }
    .grade-summary { margin: .35rem 0 .65rem; }
    .grade-section-title {
      margin: .65rem 0 .25rem;
      font-size: .9rem;
      font-weight: 700;
      color: #1f2937;
    }
    .grade-list {
      margin: 0;
      padding-inline-start: 1.35rem;
    }
    .grade-list li { margin-block: .2rem; }
    .grade-items {
      display: flex;
      flex-direction: column;
      gap: .65rem;
      margin-block-start: .5rem;
    }
    .grade-item-card {
      padding: .7rem .85rem;
      border: 1px solid #d1d5db;
      border-radius: 6px;
      background: #fff;
    }
    .grade-item-card.correct { border-left: 4px solid #16a34a; }
    .grade-item-card.wrong { border-left: 4px solid #dc2626; }
    .grade-item-header {
      display: flex;
      align-items: center;
      gap: .5rem;
      margin-block-end: .35rem;
    }
    .grade-item-title { font-weight: 700; font-size: .95rem; color: #111827; }
    .grade-item-badge {
      padding: .1rem .5rem;
      border-radius: 999px;
      font-size: .78rem;
      font-weight: 700;
    }
    .grade-item-badge.correct { background: #dcfce7; color: #166534; }
    .grade-item-badge.wrong { background: #fee2e2; color: #991b1b; }
    .grade-footer {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: .6rem;
      margin-block-start: .85rem;
      padding-block-start: .65rem;
      border-top: 1px solid #e5e7eb;
    }
    .prof-btn {
      padding: .35rem .8rem;
      border: 1px solid #7c3aed;
      border-radius: 6px;
      background: #7c3aed;
      color: #fff;
      font: inherit;
      font-size: .85rem;
      font-weight: 600;
      cursor: pointer;
    }
    .prof-btn:hover:not(:disabled) { background: #6d28d9; }
    .prof-btn:disabled { opacity: .6; cursor: wait; }
    .prof-msg { font-size: .85rem; color: #065f46; font-weight: 600; }
    .prof-msg.error { color: #991b1b; }
    .prof-diffs {
      flex-basis: 100%;
      margin: .25rem 0 0;
      padding-inline-start: 1.35rem;
      font-size: .88rem;
    }
    .prof-diffs li { margin-block: .15rem; }
    .diff-badge {
      display: inline-block;
      margin-inline-start: .35rem;
      padding: .05rem .4rem;
      border-radius: 4px;
      font-weight: 700;
      font-size: .82rem;
    }
    .diff-badge.up { background: #dcfce7; color: #166534; }
    .diff-badge.down { background: #fee2e2; color: #991b1b; }
    .diff-badge.same { background: #e5e7eb; color: #374151; }
  `;

  const addLink = (navigation, label, destination) => {
    const link = document.createElement('a');
    link.textContent = label;
    link.href = destination;
    navigation.append(link);
  };

  const exercises = document.createElement('nav');
  exercises.setAttribute('aria-label', '課題間の移動');
  const current = document.createElement('strong');
  current.textContent = `第${number}問 ${formatLabel[format]}`;
  exercises.append(current);

  if (previous) addLink(exercises, '前の課題', previous);
  if (alternate) addLink(exercises, formatLabel[otherFormat], alternate);
  if (next) addLink(exercises, '次の課題', next);

  const gradeBtn = document.createElement('button');
  gradeBtn.type = 'button';
  gradeBtn.className = 'grade-btn';
  gradeBtn.textContent = '答え合わせを依頼';
  exercises.append(gradeBtn);

  const toggleBtn = document.createElement('button');
  toggleBtn.type = 'button';
  toggleBtn.className = 'grade-toggle-btn';
  toggleBtn.textContent = '採点結果を表示';
  toggleBtn.hidden = true;
  exercises.append(toggleBtn);

  const askBtn = document.createElement('button');
  askBtn.type = 'button';
  askBtn.className = 'ask-btn';
  askBtn.textContent = 'AIに質問';
  exercises.append(askBtn);

  const problemBtn = document.createElement('button');
  problemBtn.type = 'button';
  problemBtn.className = 'problem-btn';
  problemBtn.textContent = '問題文';
  exercises.append(problemBtn);

  const previewLink = document.createElement('a');
  previewLink.className = 'preview-link';
  previewLink.textContent = '完成見本';
  previewLink.target = '_blank';
  previewLink.rel = 'noopener';
  previewLink.hidden = true;
  exercises.append(previewLink);

  const storageKey = `exercise-grade-result:${location.pathname}`;
  const askStorageKey = `exercise-ask-history:${location.pathname}`;
  const attemptStorageKey = `exercise-attempt-count:${location.pathname}`;
  const allCorrectUpdatedKey = `exercise-all-correct-updated:${location.pathname}`;
  let lastGradeData = null;
  let askHistory = [];
  let cachedExerciseMd = null;

  const getAttemptCount = () => {
    try {
      return Math.max(0, parseInt(localStorage.getItem(attemptStorageKey) || '0', 10) || 0);
    } catch {
      return 0;
    }
  };

  const setAttemptCount = (count) => {
    try {
      localStorage.setItem(attemptStorageKey, String(count));
    } catch {
      // ignore
    }
  };

  const panel = document.createElement('section');
  panel.className = 'grade-panel';
  panel.setAttribute('aria-live', 'polite');
  panel.hidden = true;

  const updateToggleLabel = () => {
    toggleBtn.textContent = panel.hidden ? '採点結果を表示' : '採点結果を隠す';
  };

  toggleBtn.addEventListener('click', () => {
    panel.hidden = !panel.hidden;
    updateToggleLabel();
  });

  const collectComputedStyles = () => {
    const elements = Array.from(document.body.querySelectorAll('*')).filter((el) => {
      const tag = el.tagName.toLowerCase();
      return tag !== 'exercise-navigation' && tag !== 'script' && tag !== 'style';
    });
    return elements.slice(0, 120).map((el) => {
      const rect = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return {
        tag: el.tagName.toLowerCase(),
        id: el.id || '',
        className: typeof el.className === 'string' ? el.className : '',
        text: (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 60),
        rect: {
          width: Math.round(rect.width * 10) / 10,
          height: Math.round(rect.height * 10) / 10,
          top: Math.round(rect.top * 10) / 10,
          left: Math.round(rect.left * 10) / 10,
        },
        styles: {
          display: cs.display,
          boxSizing: cs.boxSizing,
          width: cs.width,
          height: cs.height,
          margin: cs.margin,
          padding: cs.padding,
          borderWidth: cs.borderWidth,
          borderStyle: cs.borderStyle,
          color: cs.color,
          fontWeight: cs.fontWeight,
          flexDirection: cs.flexDirection,
          justifyContent: cs.justifyContent,
          alignItems: cs.alignItems,
          gap: cs.gap,
          gridTemplateColumns: cs.gridTemplateColumns,
        },
      };
    });
  };

  const appendListSection = (container, heading, items) => {
    if (!Array.isArray(items) || items.length === 0) return;
    const h = document.createElement('h3');
    h.className = 'grade-section-title';
    h.textContent = heading;
    const ul = document.createElement('ul');
    ul.className = 'grade-list';
    for (const item of items) {
      const li = document.createElement('li');
      li.textContent = item;
      ul.append(li);
    }
    container.append(h, ul);
  };

  const renderPanel = (
    {
      statusText,
      statusClass,
      summary,
      codeQualityScore,
      codeQualityNotes,
      items,
      reasons,
      goodPoints,
      advices,
      gradedAt,
      attemptCount,
      profUpdate,
    },
    { open = true, save = true, autoUpdateProficiency = false, autoUpdateReason = 'first' } = {},
  ) => {
    panel.innerHTML = '';

    const timestamp =
      gradedAt ||
      (statusClass !== 'error'
        ? new Date().toLocaleString('ja-JP', {
            month: 'numeric',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
          })
        : '');

    const header = document.createElement('div');
    header.className = 'grade-header';

    const headerLeft = document.createElement('div');
    const badge = document.createElement('span');
    badge.className = `grade-status ${statusClass}`;
    badge.textContent = statusText;
    headerLeft.append(badge);

    if (attemptCount && statusClass !== 'error' && statusClass !== 'neutral') {
      const attemptEl = document.createElement('span');
      attemptEl.className = 'grade-attempt';
      attemptEl.textContent = `${attemptCount}回目の採点`;
      headerLeft.append(attemptEl);
    }

    if (typeof codeQualityScore === 'number' && statusClass !== 'error' && statusClass !== 'neutral') {
      const qEl = document.createElement('span');
      qEl.className = 'grade-attempt';
      qEl.textContent = `コード品質: ${codeQualityScore}/15`;
      headerLeft.append(qEl);
    }

    if (timestamp) {
      const time = document.createElement('span');
      time.className = 'grade-time';
      time.textContent = `採点日時: ${timestamp}`;
      headerLeft.append(time);
    }

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'grade-close';
    closeBtn.textContent = '閉じる';
    closeBtn.addEventListener('click', () => {
      panel.hidden = true;
      updateToggleLabel();
    });

    header.append(headerLeft, closeBtn);
    panel.append(header);

    if (summary) {
      const p = document.createElement('p');
      p.className = 'grade-summary';
      p.textContent = summary;
      panel.append(p);
    }

    if (Array.isArray(items) && items.length > 0) {
      const itemsWrap = document.createElement('div');
      itemsWrap.className = 'grade-items';
      for (const it of items) {
        const card = document.createElement('div');
        card.className = `grade-item-card ${it.is_correct ? 'correct' : 'wrong'}`;

        const itemHeader = document.createElement('div');
        itemHeader.className = 'grade-item-header';

        const titleEl = document.createElement('span');
        titleEl.className = 'grade-item-title';
        titleEl.textContent = it.title || '問題';

        const badgeEl = document.createElement('span');
        badgeEl.className = `grade-item-badge ${it.is_correct ? 'correct' : 'wrong'}`;
        badgeEl.textContent = it.is_correct ? '正解' : '不正解';

        itemHeader.append(titleEl, badgeEl);
        card.append(itemHeader);

        appendListSection(card, '判定理由', it.reasons || []);
        appendListSection(card, 'できたこと', it.good_points || []);
        appendListSection(card, 'アドバイス・ヒント', it.advices || []);
        itemsWrap.append(card);
      }
      panel.append(itemsWrap);
    } else {
      appendListSection(panel, '判定理由', reasons);
      appendListSection(panel, 'できたこと', goodPoints);
      appendListSection(panel, 'アドバイス・ヒント', advices);
    }

    if (Array.isArray(codeQualityNotes) && codeQualityNotes.length > 0) {
      appendListSection(panel, 'コード品質の評価', codeQualityNotes);
    }

    if (statusClass !== 'error' && statusClass !== 'neutral') {
      const footer = document.createElement('div');
      footer.className = 'grade-footer';

      const profBtn = document.createElement('button');
      profBtn.type = 'button';
      profBtn.className = 'prof-btn';
      profBtn.textContent = '習熟度を更新';

      const profMsg = document.createElement('span');
      profMsg.className = 'prof-msg';

      const profDiffList = document.createElement('ul');
      profDiffList.className = 'prof-diffs';
      profDiffList.hidden = true;

      const renderProfResult = (data, prefix = '') => {
        const files = (data.updated_files || []).join('・');
        profMsg.className = 'prof-msg';
        profMsg.textContent = `✓ ${prefix}${data.message || '習熟度を更新しました。'}${files ? `（${files}）` : ''}`;
        profDiffList.innerHTML = '';
        const diffs = Array.isArray(data.diffs) ? data.diffs : [];
        if (diffs.length > 0) {
          for (const d of diffs) {
            const li = document.createElement('li');
            li.textContent = `${d.label}: ${d.before} → ${d.after}`;
            const badge = document.createElement('span');
            badge.className = `diff-badge ${d.direction || 'same'}`;
            badge.textContent = d.text;
            li.append(badge);
            profDiffList.append(li);
          }
        } else {
          const li = document.createElement('li');
          li.textContent = '習熟度の数値変化はありませんでした（→ 0.0pt）';
          profDiffList.append(li);
        }
        profDiffList.hidden = false;
      };

      const runProficiencyUpdate = async ({ isAuto = false, reason = 'first' } = {}) => {
        if (!lastGradeData || profBtn.disabled) return;
        profBtn.disabled = true;
        profBtn.textContent = isAuto ? '自動更新中...' : '更新中...';
        profMsg.className = 'prof-msg';
        profMsg.textContent = isAuto
          ? reason === 'all-correct'
            ? '全問正解のため習熟度を自動更新しています...'
            : '初回採点のため習熟度を自動更新しています...'
          : '';
        profDiffList.innerHTML = '';
        profDiffList.hidden = true;
        try {
          const askCount = askHistory.filter((m) => m.role === 'user').length;
          const askLevels = askHistory
            .filter((m) => m.role === 'assistant' && m.hintLevel)
            .map((m) => m.hintLevel);
          const currentAttempt = lastGradeData.attemptCount || getAttemptCount() || 1;
          const response = await fetch(proficiencyUrl, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              pagePath: location.pathname,
              gradeResult: lastGradeData,
              askCount,
              askLevels,
              attemptCount: currentAttempt,
            }),
          });
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || `サーバーエラー (HTTP ${response.status})`);
          }
          let prefix = '';
          if (isAuto) {
            prefix =
              reason === 'all-correct'
                ? `全問正解（${currentAttempt}回目）で自動更新: `
                : '初回採点で自動更新: ';
          }
          renderProfResult(data, prefix);
          lastGradeData.profUpdate = { data, prefix };
          if (lastGradeData.statusText === '全問正解') {
            try {
              localStorage.setItem(allCorrectUpdatedKey, '1');
            } catch {
              // ignore
            }
          }
          try {
            localStorage.setItem(storageKey, JSON.stringify(lastGradeData));
          } catch {
            // ignore
          }
        } catch (err) {
          profMsg.className = 'prof-msg error';
          profMsg.textContent =
            err instanceof TypeError
              ? 'サーバーに接続できませんでした。grade_server.py を起動してください。'
              : `エラー: ${err.message}`;
        } finally {
          profBtn.disabled = false;
          profBtn.textContent = '習熟度を更新';
        }
      };

      profBtn.addEventListener('click', () => runProficiencyUpdate({ isAuto: false }));

      footer.append(profBtn, profMsg, profDiffList);
      panel.append(footer);

      if (profUpdate && profUpdate.data) {
        renderProfResult(profUpdate.data, profUpdate.prefix || '');
      }

      if (autoUpdateProficiency) {
        queueMicrotask(() => runProficiencyUpdate({ isAuto: true, reason: autoUpdateReason }));
      }
    }

    panel.hidden = !open;
    toggleBtn.hidden = false;
    updateToggleLabel();

    if (save && statusClass !== 'error' && statusClass !== 'neutral') {
      lastGradeData = {
        statusText,
        statusClass,
        summary,
        code_quality_score: typeof codeQualityScore === 'number' ? codeQualityScore : null,
        codeQualityScore: typeof codeQualityScore === 'number' ? codeQualityScore : null,
        codeQualityNotes: Array.isArray(codeQualityNotes) ? codeQualityNotes : [],
        items: Array.isArray(items) ? items : [],
        reasons,
        goodPoints,
        advices,
        gradedAt: timestamp,
        attemptCount: attemptCount || getAttemptCount() || 1,
        profUpdate: profUpdate || null,
      };
      try {
        localStorage.setItem(storageKey, JSON.stringify(lastGradeData));
      } catch {
        // localStorage が使えない環境は無視
      }
    } else if (statusClass !== 'error' && statusClass !== 'neutral') {
      lastGradeData = {
        statusText,
        statusClass,
        summary,
        code_quality_score: typeof codeQualityScore === 'number' ? codeQualityScore : null,
        codeQualityScore: typeof codeQualityScore === 'number' ? codeQualityScore : null,
        codeQualityNotes: Array.isArray(codeQualityNotes) ? codeQualityNotes : [],
        items: Array.isArray(items) ? items : [],
        reasons,
        goodPoints,
        advices,
        gradedAt: timestamp,
        attemptCount: attemptCount || getAttemptCount() || 1,
        profUpdate: profUpdate || null,
      };
    }
  };

  try {
    const saved = localStorage.getItem(storageKey);
    if (saved) {
      renderPanel(JSON.parse(saved), { open: false, save: false });
    }
  } catch {
    // 復元できない場合は無視
  }

  // --- AIに質問パネル ---
  const askPanel = document.createElement('section');
  askPanel.className = 'ask-panel';
  askPanel.setAttribute('aria-live', 'polite');
  askPanel.hidden = true;

  const askHeader = document.createElement('div');
  askHeader.className = 'ask-header';
  const askTitle = document.createElement('span');
  askTitle.className = 'ask-title';
  askTitle.textContent = 'AI講師に質問（答えは書かずヒントで案内します）';
  const askActions = document.createElement('div');
  askActions.className = 'ask-actions';

  const askClearBtn = document.createElement('button');
  askClearBtn.type = 'button';
  askClearBtn.className = 'grade-close';
  askClearBtn.textContent = '履歴クリア';

  const askCloseBtn = document.createElement('button');
  askCloseBtn.type = 'button';
  askCloseBtn.className = 'grade-close';
  askCloseBtn.textContent = '閉じる';
  askCloseBtn.addEventListener('click', () => {
    askPanel.hidden = true;
  });

  askActions.append(askClearBtn, askCloseBtn);
  askHeader.append(askTitle, askActions);

  const askLog = document.createElement('div');
  askLog.className = 'ask-log';

  const askForm = document.createElement('form');
  askForm.className = 'ask-form';
  const askInput = document.createElement('textarea');
  askInput.className = 'ask-input';
  askInput.rows = 2;
  askInput.placeholder = '例: widthを240pxにしたのに大きく見えるのはなぜ？（Ctrl+Enterで送信）';
  const askSendBtn = document.createElement('button');
  askSendBtn.type = 'submit';
  askSendBtn.className = 'ask-send';
  askSendBtn.textContent = '送信';
  askForm.append(askInput, askSendBtn);

  askPanel.append(askHeader, askLog, askForm);

  const saveAskHistory = () => {
    try {
      localStorage.setItem(askStorageKey, JSON.stringify(askHistory.slice(-20)));
    } catch {
      // ignore
    }
  };

  const renderAskLog = () => {
    askLog.innerHTML = '';
    if (askHistory.length === 0) {
      const empty = document.createElement('p');
      empty.className = 'ask-empty';
      empty.textContent = '分からないことや、採点結果で気になった点を質問できます。';
      askLog.append(empty);
      return;
    }
    for (const msg of askHistory) {
      const div = document.createElement('div');
      div.className = `ask-msg ${msg.role}`;
      const p = document.createElement('div');
      p.textContent = msg.content;
      div.append(p);
      if (Array.isArray(msg.checkPoints) && msg.checkPoints.length > 0) {
        appendListSection(div, '次に確認すること・ヒント', msg.checkPoints);
      }
      askLog.append(div);
    }
    askLog.scrollTop = askLog.scrollHeight;
  };

  try {
    const savedAsk = localStorage.getItem(askStorageKey);
    if (savedAsk) {
      const parsed = JSON.parse(savedAsk);
      if (Array.isArray(parsed)) askHistory = parsed;
    }
  } catch {
    // ignore
  }
  renderAskLog();

  askBtn.addEventListener('click', () => {
    askPanel.hidden = !askPanel.hidden;
    if (!askPanel.hidden) askInput.focus();
  });

  askClearBtn.addEventListener('click', () => {
    askHistory = [];
    saveAskHistory();
    renderAskLog();
  });

  askInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      askForm.requestSubmit();
    }
  });

  askForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const question = askInput.value.trim();
    if (!question || askSendBtn.disabled) return;

    const historyForApi = askHistory
      .filter((m) => m.role === 'user' || m.role === 'assistant')
      .map((m) => ({ role: m.role, content: m.content }));

    askHistory.push({ role: 'user', content: question });
    askInput.value = '';
    renderAskLog();

    askSendBtn.disabled = true;
    askSendBtn.textContent = '回答中...';
    try {
      const response = await fetch(askUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          pagePath: location.pathname,
          computedStyles: collectComputedStyles(),
          question,
          history: historyForApi,
          lastGrade: lastGradeData,
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || `サーバーエラー (HTTP ${response.status})`);
      }
      askHistory.push({
        role: 'assistant',
        content: data.answer || '回答を取得できませんでした。',
        hintLevel: data.hint_level || 'hint',
        checkPoints: data.check_points || [],
      });
      saveAskHistory();
      renderAskLog();
    } catch (err) {
      const isNetworkError = err instanceof TypeError;
      askHistory.push({
        role: 'error',
        content: isNetworkError
          ? '採点サーバーに接続できませんでした。`python tools/grade_server.py` が起動しているか確認してください。'
          : err.message,
      });
      renderAskLog();
    } finally {
      askSendBtn.disabled = false;
      askSendBtn.textContent = '送信';
    }
  });

  gradeBtn.addEventListener('click', async () => {
    gradeBtn.disabled = true;
    gradeBtn.textContent = '採点中...';
    try {
      const response = await fetch(graderUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          pagePath: location.pathname,
          computedStyles: collectComputedStyles(),
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || `サーバーエラー (HTTP ${response.status})`);
      }

      const isUngradable = Boolean(data.ungradable) || String(data.status || '').startsWith('判定不可');
      if (isUngradable) {
        renderPanel(
          {
            statusText: data.status || '判定不可（問題文なし）',
            statusClass: 'neutral',
            summary: data.summary || '',
            items: [],
            reasons: data.reasons || [],
            goodPoints: [],
            advices: data.advices || [],
          },
          { open: true, save: false, autoUpdateProficiency: false },
        );
        return;
      }

      let statusClass = 'partial';
      if (data.status === '全問正解') statusClass = 'all-correct';
      else if (data.status === '全て不正解') statusClass = 'all-wrong';

      let isFirstGrade = true;
      let alreadyAllCorrectUpdated = false;
      try {
        isFirstGrade = !localStorage.getItem(storageKey);
        alreadyAllCorrectUpdated = localStorage.getItem(allCorrectUpdatedKey) === '1';
      } catch {
        isFirstGrade = false;
      }

      const nextAttempt = getAttemptCount() + 1;
      setAttemptCount(nextAttempt);

      const isAllCorrectNow = data.status === '全問正解';
      const shouldAutoUpdate = isFirstGrade || (isAllCorrectNow && !alreadyAllCorrectUpdated);
      const autoReason = isFirstGrade ? 'first' : 'all-correct';

      renderPanel(
        {
          statusText: data.status || '判定完了',
          statusClass,
          summary: data.summary || '',
          codeQualityScore: data.code_quality_score,
          codeQualityNotes: data.code_quality_notes || [],
          items: data.items || [],
          reasons: data.reasons || [],
          goodPoints: data.good_points || [],
          advices: data.advices || [],
          attemptCount: nextAttempt,
        },
        {
          open: true,
          save: true,
          autoUpdateProficiency: shouldAutoUpdate,
          autoUpdateReason: autoReason,
        },
      );
    } catch (err) {
      const isNetworkError = err instanceof TypeError;
      renderPanel({
        statusText: '採点エラー',
        statusClass: 'error',
        summary: isNetworkError
          ? 'ローカルの採点サーバーに接続できませんでした。'
          : err.message,
        reasons: [],
        goodPoints: [],
        advices: isNetworkError
          ? [
              'ターミナルで `python tools/grade_server.py` を起動してからもう一度押してください。',
              '.env に AZURE_OPENAI_API_KEY が設定されていることも確認してください。',
            ]
          : ['設定（.env の API キーやモデル名）を確認してもう一度お試しください。'],
      });
    } finally {
      gradeBtn.disabled = false;
      gradeBtn.textContent = '答え合わせを依頼';
    }
  });

  root.append(style, exercises);

  const headings = document.querySelectorAll('body h1, body h2');
  if (noSectionLinks === undefined && headings.length > 1) {
    const sections = document.createElement('nav');
    sections.setAttribute('aria-label', 'ページ内の見出し');
    let nextSection = 1;
    for (const heading of headings) {
      if (!heading.id) {
        let id;
        do {
          id = `exercise-section-${nextSection++}`;
        } while (document.getElementById(id));
        heading.id = id;
      }
      addLink(sections, heading.textContent.trim(), `#${encodeURIComponent(heading.id)}`);
    }
    root.append(sections);
  }

  // --- 問題文パネル ＆ 完成見本リンク ---
  const problemPanel = document.createElement('section');
  problemPanel.className = 'problem-panel';
  problemPanel.hidden = true;

  const appendInlineFormatted = (parent, text) => {
    const tokenRe = /(`[^`]+`|\*\*[^*]+\*\*)/g;
    let lastIndex = 0;
    let m;
    while ((m = tokenRe.exec(text)) !== null) {
      if (m.index > lastIndex) {
        parent.append(document.createTextNode(text.slice(lastIndex, m.index)));
      }
      const token = m[0];
      if (token.startsWith('`')) {
        const code = document.createElement('code');
        code.textContent = token.slice(1, -1);
        parent.append(code);
      } else {
        const strong = document.createElement('strong');
        strong.textContent = token.slice(2, -2);
        parent.append(strong);
      }
      lastIndex = tokenRe.lastIndex;
    }
    if (lastIndex < text.length) {
      parent.append(document.createTextNode(text.slice(lastIndex)));
    }
  };

  const renderProblemMarkdown = (md) => {
    problemPanel.innerHTML = '';

    const header = document.createElement('div');
    header.className = 'grade-header';
    const title = document.createElement('strong');
    title.textContent = `問題文（第${number}問）`;
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'grade-close';
    closeBtn.textContent = '閉じる';
    closeBtn.addEventListener('click', () => {
      problemPanel.hidden = true;
    });
    header.append(title, closeBtn);
    problemPanel.append(header);

    let currentUl = null;
    for (const rawLine of md.split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line) {
        currentUl = null;
        continue;
      }
      const headingMatch = /^(#{1,3})\s+(.*)$/.exec(line);
      if (headingMatch) {
        currentUl = null;
        const level = headingMatch[1].length;
        const h = document.createElement(`h${level}`);
        appendInlineFormatted(h, headingMatch[2]);
        problemPanel.append(h);
        continue;
      }
      if (/^[-*]\s+/.test(line)) {
        if (!currentUl) {
          currentUl = document.createElement('ul');
          problemPanel.append(currentUl);
        }
        const li = document.createElement('li');
        appendInlineFormatted(li, line.replace(/^[-*]\s+/, ''));
        currentUl.append(li);
        continue;
      }
      currentUl = null;
      const p = document.createElement('p');
      appendInlineFormatted(p, line);
      problemPanel.append(p);
    }
  };

  const loadExerciseMeta = async () => {
    if (cachedExerciseMd !== null) return cachedExerciseMd;
    try {
      const res = await fetch(`${exerciseUrl}?pagePath=${encodeURIComponent(location.pathname)}`);
      if (res.ok) {
        const data = await res.json();
        if (data.preview_href) {
          previewLink.href = data.preview_href;
          previewLink.hidden = false;
        }
        cachedExerciseMd = data.exercise_md || '';
        return cachedExerciseMd;
      }
    } catch {
      // サーバー未起動時は相対パスからフォールバック取得
    }

    const previewCandidate = `preview/${number}_${format}.html`;
    try {
      const headRes = await fetch(previewCandidate, { method: 'HEAD' });
      if (headRes.ok) {
        previewLink.href = previewCandidate;
        previewLink.hidden = false;
      }
    } catch {
      // ignore
    }

    try {
      const mdRes = await fetch(`exercises/${number}.md`);
      if (mdRes.ok) {
        cachedExerciseMd = await mdRes.text();
        return cachedExerciseMd;
      }
    } catch {
      // ignore
    }

    cachedExerciseMd = '';
    return cachedExerciseMd;
  };

  // ページ読み込み時に完成見本の有無だけ静かに確認
  loadExerciseMeta();

  problemBtn.addEventListener('click', async () => {
    if (!problemPanel.hidden) {
      problemPanel.hidden = true;
      return;
    }
    const md = await loadExerciseMeta();
    renderProblemMarkdown(md || '問題文ファイルを読み込めませんでした。');
    problemPanel.hidden = false;
  });

  root.append(panel, askPanel, problemPanel);
  document.body.prepend(host);
})();
