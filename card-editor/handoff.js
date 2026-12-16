'use strict';
function cardNewsLink(article, label = '[카드뉴스 제작]') {
  const link = document.createElement('a');
  link.href = '/admin';
  link.className = 'draft-action';
  link.textContent = label;
  link.addEventListener('click', () => {
    const source = typeof article === 'function' ? article() : article;
    sessionStorage.setItem('semiradar-card-source', JSON.stringify({
      title: source.title, url: source.url,
      date: source.date || source.published || '', publisher: source.publisher || source.issuer || '',
      paragraphs: (source.paragraphs || []).filter(line => !line.startsWith('## ')).slice(0, 3)
    }));
  });
  return link;
}
