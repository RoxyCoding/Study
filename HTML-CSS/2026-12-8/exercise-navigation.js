(() => {
  const page = /\/(\d{2})_(fill|scratch)\.html$/.exec(location.pathname);
  if (!page) return;

  const [, number, format] = page;
  const exercise = Number(number);
  const lastExercise = 10;
  const otherFormat = format === 'fill' ? 'scratch' : 'fill';
  const formatLabel = { fill: '穴埋め用', scratch: '一から書く用' };
  const fileName = (value, kind) => `${String(value).padStart(2, '0')}_${kind}.html`;

  const host = document.createElement('exercise-navigation');
  const root = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  style.textContent = `
    :host { display: block; margin-block-end: 1rem; }
    nav { display: flex; flex-wrap: wrap; align-items: center; gap: .25rem .85rem; }
    nav + nav { margin-block-start: .25rem; }
    a { display: inline-block; padding-block: .25rem; }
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

  if (exercise > 1) addLink(exercises, '前の課題', fileName(exercise - 1, format));
  addLink(exercises, formatLabel[otherFormat], fileName(exercise, otherFormat));
  if (exercise < lastExercise) addLink(exercises, '次の課題', fileName(exercise + 1, format));
  root.append(style, exercises);

  // 第3問のページ内リンクは学習者が実装する。
  const headings = document.querySelectorAll('body h1, body h2');
  if (exercise !== 3 && headings.length > 1) {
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

  document.body.prepend(host);
})();
