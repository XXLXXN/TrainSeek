export function AdminUsersPage({ bootstrap }) {
  const { message, urls, users } = bootstrap;

  return (
    <>
      <header className="topbar">
        <a className="brand" href={urls.home}>路线车次查询</a>
        <nav className="top-actions">
          <a href={urls.home}>返回查询</a>
          <form method="post" action={urls.logout}>
            <button className="link-button" type="submit">退出登录</button>
          </form>
        </nav>
      </header>

      <main className="page">
        <section className="panel">
          <div className="section-head">
            <div>
              <h1>用户管理</h1>
              <p>管理 trainseek_manage.users 中的账号状态。密码不会在后台展示。</p>
            </div>
          </div>

          {message ? <div className="notice">{message}</div> : null}

          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>账号</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>注册时间</th>
                  <th>最后登录</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => (
                  <tr key={user.id}>
                    <td>{user.id}</td>
                    <td>{user.username}</td>
                    <td>{user.role === "admin" ? "管理员" : "用户"}</td>
                    <td>{user.is_active ? "启用" : "禁用"}</td>
                    <td>{user.created_at || "-"}</td>
                    <td>{user.last_login_at || "-"}</td>
                    <td>
                      {user.role === "admin" ? (
                        <span className="muted-text">不可禁用</span>
                      ) : (
                        <form method="post" action={user.toggle_url}>
                          <button className="small-button" type="submit">{user.is_active ? "禁用" : "启用"}</button>
                        </form>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </>
  );
}
