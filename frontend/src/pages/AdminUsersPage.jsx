import { Ban, CheckCircle2, Shield, UsersRound } from "lucide-react";

import { AppHeader } from "../components/AppHeader.jsx";

export function AdminUsersPage({ bootstrap }) {
  const { currentUser, isAdmin, message, urls, users } = bootstrap;
  const activeCount = users.filter((user) => user.is_active).length;

  return (
    <>
      <AppHeader currentUser={currentUser} isAdmin={isAdmin} urls={urls} />
      <main className="admin-layout">
        <header className="admin-heading">
          <div><span className="eyebrow"><Shield size={15} />账户权限</span><h1>用户管理</h1><p>查看账号状态并控制普通用户的访问权限。</p></div>
          <div className="admin-metrics"><span><UsersRound size={18} /><strong>{users.length}</strong>全部用户</span><span><CheckCircle2 size={18} /><strong>{activeCount}</strong>启用中</span></div>
        </header>
        {message ? <div className="inline-alert">{message}</div> : null}
        <section className="admin-table-shell">
          <table className="admin-table">
            <thead><tr><th>账号</th><th>角色</th><th>状态</th><th>注册时间</th><th>最后登录</th><th>操作</th></tr></thead>
            <tbody>
              {users.map((user) => (
                <tr key={user.id}>
                  <td data-label="账号"><strong>{user.username}</strong><small>#{user.id}</small></td>
                  <td data-label="角色"><span className={`role-badge ${user.role === "admin" ? "is-admin" : ""}`}>{user.role === "admin" ? "管理员" : "用户"}</span></td>
                  <td data-label="状态"><span className={`status-dot ${user.is_active ? "is-active" : ""}`}><i></i>{user.is_active ? "启用" : "禁用"}</span></td>
                  <td data-label="注册时间">{user.created_at || "-"}</td>
                  <td data-label="最后登录">{user.last_login_at || "-"}</td>
                  <td data-label="操作">
                    {user.role === "admin" ? <span className="muted-action"><Shield size={15} />受保护</span> : (
                      <form method="post" action={user.toggle_url}><button className={user.is_active ? "danger-action" : "enable-action"} type="submit">{user.is_active ? <Ban size={15} /> : <CheckCircle2 size={15} />}{user.is_active ? "禁用" : "启用"}</button></form>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </main>
    </>
  );
}
