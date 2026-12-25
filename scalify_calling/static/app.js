document.querySelectorAll("form").forEach((form) => {
  form.addEventListener("submit", () => {
    const button = form.querySelector("button[type='submit']");
    if (!button) {
      return;
    }
    window.setTimeout(() => {
      button.disabled = true;
    }, 0);
  });
});
