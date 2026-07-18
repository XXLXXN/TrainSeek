export function AuthPage({ bootstrap }) {
  const { error, mode, nextUrl, urls } = bootstrap;
  const isLogin = mode === "login";

  return (
    <>
      <header className="topbar">
        <a className="brand" href={urls.home}>路线车次查询</a>
        <nav className="top-actions">
          <a href={urls.home}>返回查询</a>
        </nav>
      </header>

      <main className="page auth-page">
        <section className="panel auth-card">
          <h1>{isLogin ? "登录" : "注册账号"}</h1>
          <p>{isLogin ? "登录后可使用 AI 助手筛选路线。" : "输入想要的账号和密码即可注册。"}</p>

          {error ? <div className="notice">{error}</div> : null}

          <form className="auth-form" method="post">
            <input type="hidden" name="next" defaultValue={nextUrl} />
            <label>
              账号
              <input name="username" autoComplete="username" required maxLength="64" />
            </label>
            <label>
              密码
              <input
                name="password"
                type="password"
                autoComplete={isLogin ? "current-password" : "new-password"}
                required
                minLength="6"
              />
            </label>
            <button type="submit">{isLogin ? "登录" : "注册并登录"}</button>
          </form>

          {isLogin ? (
            <p className="auth-switch">还没有账号？<a href={urls.register}>直接注册</a></p>
          ) : (
            <p className="auth-switch">已有账号？<a href={urls.login}>去登录</a></p>
          )}
        </section>
      </main>
    </>
  );
}
