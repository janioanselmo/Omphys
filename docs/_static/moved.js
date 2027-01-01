/* A page that was divided keeps the addresses of its old sections: each one is an empty span
   before the link to where the section is now (docs/reference/model-file.md). */
(() => {
  const old = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  const link = old?.matches("td span:empty") && old.parentElement.querySelector("a[href]");
  if (link) location.replace(link.href);
})();
