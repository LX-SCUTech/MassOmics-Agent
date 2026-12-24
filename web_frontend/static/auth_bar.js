(() => {
  const account = document.getElementById("accountName");
  const logout = document.getElementById("logoutBtn");
  const { t, onLangChange } = window.MassI18n;
  let notice = "";
  let username = "";

  function render() {
    if (!account) return;
    account.textContent = notice ? t(notice) : username;
    account.title = t("auth.account");
  }

  async function loadAccount() {
    if (!account) return;
    try {
      const res = await fetch("/api/auth/me", {cache: "no-store"});
      if (res.status === 401) return location.assign("/login");
      if (!res.ok) throw new Error();
      username = (await res.json()).username;
      if (!username) throw new Error();
    } catch {
      notice ||= "auth.unavailable";
    }
    render();
  }

  logout?.addEventListener("click", async () => {
    logout.disabled = true;
    try {
      const res = await fetch("/api/auth/logout", {method: "POST"});
      if (!res.ok && res.status !== 401) throw new Error();
      location.assign("/login");
    } catch {
      notice = "auth.logoutFail";
      logout.disabled = false;
      render();
    }
  });
  onLangChange(render);
  loadAccount();
})();
