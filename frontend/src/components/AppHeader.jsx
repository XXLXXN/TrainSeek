import { LogIn, LogOut, Shield, TrainFront, UserRoundPlus } from "lucide-react";

export function AppHeader({ currentUser, isAdmin, urls, compact = false }) {
  return (
    <header className={`app-header ${compact ? "is-compact" : ""}`}>
      <a className="app-brand" href={urls.home} aria-label="TrainSeek 首页">
        <span className="brand-mark"><TrainFront size={20} /></span>
        <span>TrainSeek</span>
      </a>
      <nav className="header-actions" aria-label="账户导航">
        {currentUser ? (
          <>
            <span className="account-name">{currentUser.username}</span>
            {isAdmin ? (
              <a className="icon-text-link" href={urls.adminUsers}><Shield size={16} />管理</a>
            ) : null}
            <form method="post" action={urls.logout}>
              <button className="icon-button" type="submit" title="退出登录" aria-label="退出登录">
                <LogOut size={18} />
              </button>
            </form>
          </>
        ) : (
          <>
            <a className="icon-text-link" href={urls.login}><LogIn size={16} />登录</a>
            <a className="icon-text-link header-register" href={urls.register}><UserRoundPlus size={16} />注册</a>
          </>
        )}
      </nav>
    </header>
  );
}
