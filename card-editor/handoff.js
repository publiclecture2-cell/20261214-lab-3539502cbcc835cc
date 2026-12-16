'use strict';
function cardNewsLink(article) {
  const link = document.createElement('a');
  link.href = '/admin';
  link.className = 'draft-action';
  link.textContent = '[카드뉴스 제작]';
  link.addEventListener('click', () => {
    sessionStorage.setItem('semiradar-card-source', JSON.stringify({
      title: article.title, url: article.url,
      date: article.date || article.published || '', publisher: article.publisher || article.issuer || '',
      paragraphs: (article.paragraphs || []).filter(line => !line.startsWith('## ')).slice(0, 3)
    }));
  });
  return link;
}
