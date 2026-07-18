export function HomeSessionActions({ currentUser, isAdmin, urls }) {
  if (currentUser) {
    return (
      <nav className="top-actions">
        <span className="user-pill">{currentUser.username}</span>
        {isAdmin ? <a href={urls.adminUsers}>管理</a> : null}
        <form method="post" action={urls.logout}>
          <button className="link-button" type="submit">退出登录</button>
        </form>
      </nav>
    );
  }

  return (
    <nav className="top-actions">
      <a href={urls.login}>登录</a>
      <a href={urls.register}>注册</a>
    </nav>
  );
}

export function ResultSessionActions({ currentUser, isAdmin, urls }) {
  if (currentUser) {
    return (
      <nav className="result-actions">
        <span className="user-pill">{currentUser.username}</span>
        {isAdmin ? <a href={urls.adminUsers}>管理</a> : null}
        <form method="post" action={urls.logout}>
          <button className="link-button" type="submit">退出</button>
        </form>
      </nav>
    );
  }

  return (
    <nav className="result-actions">
      <a href={urls.login}>登录</a>
    </nav>
  );
}
