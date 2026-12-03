import { Component } from "react";
import axios from "axios";
import "../../styling/MenuComponent.scss";
import { Link } from "react-router-dom";
import abacusLogo from "../../images/AbacusLogo.png";

import {
    FaHome,
    FaSignOutAlt,
    FaChalkboardTeacher,
    FaUserCircle,
    FaQuestionCircle,
    FaClipboardList,
    FaTrophy,
} from "react-icons/fa";

interface MenuComponentProps {
    variant?: "app" | "home" | "public";
    onScrollToSection?: (key: "about" | "event" | "rules") => void;
    onRequestHelp?: () => void;
    onUserRole?: (role: "admin" | "competition-admin" | "teacher" | "student") => void;
}

type DashboardInfo = {
    label: string;
    path: string;
};

interface MenuComponentState {
    dashboardLabel: string;
    dashboardPath: string;
    isRoleLoaded: boolean;
    isStudent: boolean;
    isAdminRole: boolean;
    isCompetitionAdmin: boolean;
}

class MenuComponent extends Component<MenuComponentProps, MenuComponentState> {
    constructor(props: MenuComponentProps) {
        super(props);
        this.state = {
            dashboardLabel: "Dashboard",
            dashboardPath: "/home",
            isRoleLoaded: false,
            isStudent: false,
            isAdminRole: false,
            isCompetitionAdmin: false,
        };
    }

    isLoggedIn = () => localStorage.getItem("AUTOTA_AUTH_TOKEN") !== null;

    componentDidMount() {
        if (this.isLoggedIn()) {
            this.fetchDashboardRoute();
        }
    }

    goHome = () => {
        window.location.replace("/home");
    };

    handleLogout = () => {
        localStorage.removeItem("AUTOTA_AUTH_TOKEN");
        window.location.replace("/home");
    };

    fetchDashboardRoute = async (): Promise<DashboardInfo> => {
        try {
            const token = localStorage.getItem("AUTOTA_AUTH_TOKEN");
            const res = await axios.get(`${import.meta.env.VITE_API_URL}/auth/get-role`, {
                headers: {
                    Authorization: `Bearer ${token}`,
                },
            });

            const status = String(res.data?.status || "");
            const role = Number(res.data?.role);

            if (status === "student") {
                const info = { label: "Problem Select", path: "/student/problems" };
                this.setState({
                    dashboardLabel: info.label,
                    dashboardPath: info.path,
                    isRoleLoaded: true,
                    isStudent: true,
                    isAdminRole: false,
                    isCompetitionAdmin: false,
                });
                this.props.onUserRole?.("student");
                return info;
            }

            if (status === "admin") {
                const isAdmin = role === 1;
                if (isAdmin) {
                    const info = { label: "Admin Menu", path: "/admin" };
                    this.setState({
                        dashboardLabel: info.label,
                        dashboardPath: info.path,
                        isRoleLoaded: true,
                        isStudent: false,
                        isAdminRole: true,
                        isCompetitionAdmin: false,
                    });
                    this.props.onUserRole?.("admin");
                    return info;
                }

                if (role === 2) {
                    const info = { label: "Competition Admin", path: "/competition-admin" };
                    this.setState({
                        dashboardLabel: info.label,
                        dashboardPath: info.path,
                        isRoleLoaded: true,
                        isStudent: false,
                        isAdminRole: false,
                        isCompetitionAdmin: true,
                    });
                    this.props.onUserRole?.("competition-admin");
                    return info;
                }

                const info = { label: "Team Manage", path: "/teacher/team-manage" };

                this.setState({
                    dashboardLabel: info.label,
                    dashboardPath: info.path,
                    isRoleLoaded: true,
                    isStudent: false,
                    isAdminRole: false,
                    isCompetitionAdmin: false,
                });
                this.props.onUserRole?.("teacher");
                return info;
            }

            const fallback = { label: "Dashboard", path: "/home" };
            this.setState({
                dashboardLabel: fallback.label,
                dashboardPath: fallback.path,
                isRoleLoaded: true,
                isStudent: false,
                isAdminRole: false,
                isCompetitionAdmin: false,
            });
            this.props.onUserRole?.("student");
            return fallback;
        } catch {
            const fallback = { label: "Dashboard", path: "/home" };
            this.setState({
                dashboardLabel: fallback.label,
                dashboardPath: fallback.path,
                isRoleLoaded: true,
                isStudent: false,
                isAdminRole: false,
                isCompetitionAdmin: false,
            });
            this.props.onUserRole?.("student");
            return fallback;
        }
    };

    handleRoleHome = () => {
        if (this.state.isRoleLoaded) {
            window.location.replace(this.state.dashboardPath);
            return;
        }

        this.fetchDashboardRoute()
            .then((info) => window.location.replace(info.path))
            .catch(() => window.location.replace("/home"));
    };

    render() {
        const variant = this.props.variant ?? "app";
        const isPublic = variant === "public";
        const isHome = variant === "home";
        const loggedIn = this.isLoggedIn();

        return (
            <nav className="menu menu--top menu--inverted menu--borderless menu--huge">
                <div className="menu__container">
                    {isHome ? (
                        <>
                            <button
                                type="button"
                                className="menu__brand"
                                onClick={this.goHome}
                                aria-label="Home"
                            >
                                <img className="menu__brandImg" src={abacusLogo} alt="Abacus logo" />
                            </button>

                            <div className="menu__homeLinks" aria-label="Home navigation">
                                <button
                                    type="button"
                                    className="menu__item"
                                    onClick={() => this.props.onScrollToSection?.("about")}
                                >
                                    About
                                </button>
                                <button
                                    type="button"
                                    className="menu__item"
                                    onClick={() => this.props.onScrollToSection?.("event")}
                                >
                                    Event
                                </button>
                                <button
                                    type="button"
                                    className="menu__item"
                                    onClick={() => this.props.onScrollToSection?.("rules")}
                                >
                                    Registration & Rules
                                </button>
                            </div>

                            <div className="menu__right">
                                <Link className="menu__item" to="/scoreboard">
                                    <FaTrophy className="menu__icon" aria-hidden="true" />
                                    <span className="menu__text">Scoreboard</span>
                                </Link>
                                {loggedIn ? (
                                    <>
                                        {this.state.isRoleLoaded && this.state.isStudent && (
                                            <Link
                                                to="/student/help-requests"
                                                className="menu__item menu__item--link"
                                                title="My Help Requests"
                                            >
                                                <FaQuestionCircle
                                                    className="menu__icon"
                                                    aria-hidden="true"
                                                />
                                                <span className="menu__text">Help Requests</span>
                                            </Link>
                                        )}
                                        {this.state.isRoleLoaded &&
                                            !this.state.isStudent &&
                                            !this.state.isCompetitionAdmin &&
                                            !this.state.isAdminRole && (
                                                <Link
                                                    to="/teacher/help-requests"
                                                    className="menu__item menu__item--link"
                                                    title="My Help Requests"
                                                >
                                                    <FaQuestionCircle
                                                        className="menu__icon"
                                                        aria-hidden="true"
                                                    />
                                                    <span className="menu__text">Help Requests</span>
                                                </Link>
                                            )}
                                        {this.state.isRoleLoaded && this.state.isAdminRole && (
                                            <Link
                                                to="/admin/help-requests"
                                                className="menu__item menu__item--link"
                                                title="View Help Queue"
                                            >
                                                <FaClipboardList
                                                    className="menu__icon"
                                                    aria-hidden="true"
                                                />
                                                <span className="menu__text">Help Queue</span>
                                            </Link>
                                        )}
                                        <button
                                            type="button"
                                            className="menu__item"
                                            onClick={this.handleRoleHome}
                                        >
                                            <FaHome className="menu__icon" aria-hidden="true" />
                                            <span className="menu__text">
                                                {this.state.dashboardLabel}
                                            </span>
                                        </button>
                                        <button
                                            type="button"
                                            className="menu__item menu__item--link menu__logout"
                                            onClick={this.handleLogout}
                                            title="Log Out"
                                        >
                                            <FaSignOutAlt className="menu__icon" aria-hidden="true" />
                                            <span className="menu__text">Log Out</span>
                                        </button>
                                    </>
                                ) : (
                                    <>
                                        <Link className="menu__item" to="/teacher-login">
                                            <FaChalkboardTeacher
                                                className="menu__icon"
                                                aria-hidden="true"
                                            />
                                            <span className="menu__text">Teacher Login</span>
                                        </Link>
                                        <Link className="menu__item" to="/student-login">
                                            <FaUserCircle className="menu__icon" aria-hidden="true" />
                                            <span className="menu__text">Student Login</span>
                                        </Link>
                                    </>
                                )}
                            </div>
                        </>
                    ) : isPublic ? (
                        <>
                            <Link to="/home" className="menu__brand" aria-label="Home">
                                <img className="menu__brandImg" src={abacusLogo} alt="Abacus logo" />
                            </Link>

                            <div className="menu__spacer" />

                            <div className="menu__right">
                                <Link className="menu__item" to="/scoreboard">
                                    <FaTrophy className="menu__icon" aria-hidden="true" />
                                    <span className="menu__text">Scoreboard</span>
                                </Link>
                                {loggedIn ? (
                                    <>
                                        {this.state.isRoleLoaded && this.state.isStudent && (
                                            <Link
                                                to="/student/help-requests"
                                                className="menu__item menu__item--link"
                                                title="My Help Requests"
                                            >
                                                <FaQuestionCircle
                                                    className="menu__icon"
                                                    aria-hidden="true"
                                                />
                                                <span className="menu__text">Help Requests</span>
                                            </Link>
                                        )}
                                        {this.state.isRoleLoaded &&
                                            !this.state.isStudent &&
                                            !this.state.isCompetitionAdmin &&
                                            !this.state.isAdminRole && (
                                                <Link
                                                    to="/teacher/help-requests"
                                                    className="menu__item menu__item--link"
                                                    title="My Help Requests"
                                                >
                                                    <FaQuestionCircle
                                                        className="menu__icon"
                                                        aria-hidden="true"
                                                    />
                                                    <span className="menu__text">Help Requests</span>
                                                </Link>
                                            )}
                                        {this.state.isRoleLoaded && this.state.isAdminRole && (
                                            <Link
                                                to="/admin/help-requests"
                                                className="menu__item menu__item--link"
                                                title="View Help Queue"
                                            >
                                                <FaClipboardList
                                                    className="menu__icon"
                                                    aria-hidden="true"
                                                />
                                                <span className="menu__text">Help Queue</span>
                                            </Link>
                                        )}
                                        <button
                                            type="button"
                                            className="menu__item"
                                            onClick={this.handleRoleHome}
                                        >
                                            <FaHome className="menu__icon" aria-hidden="true" />
                                            <span className="menu__text">
                                                {this.state.dashboardLabel}
                                            </span>
                                        </button>
                                        <button
                                            type="button"
                                            className="menu__item menu__item--link menu__logout"
                                            onClick={this.handleLogout}
                                            title="Log Out"
                                        >
                                            <FaSignOutAlt className="menu__icon" aria-hidden="true" />
                                            <span className="menu__text">Log Out</span>
                                        </button>
                                    </>
                                ) : (
                                    <>
                                        <Link className="menu__item" to="/teacher-login">
                                            <FaChalkboardTeacher
                                                className="menu__icon"
                                                aria-hidden="true"
                                            />
                                            <span className="menu__text">Teacher Login</span>
                                        </Link>
                                        <Link className="menu__item" to="/student-login">
                                            <FaUserCircle className="menu__icon" aria-hidden="true" />
                                            <span className="menu__text">Student Login</span>
                                        </Link>
                                    </>
                                )}
                            </div>
                        </>
                    ) : (
                        <>
                            <button
                                type="button"
                                className="menu__item menu__item--header menu__item--brand"
                                onClick={this.goHome}
                                aria-label="Home"
                            >
                                <img
                                    className="menu__brandImg menu__brandImg--inline"
                                    src={abacusLogo}
                                    alt="Abacus logo"
                                />
                            </button>

                            <div className="menu__right">
                                <Link className="menu__item" to="/scoreboard">
                                    <FaTrophy className="menu__icon" aria-hidden="true" />
                                    <span className="menu__text">Scoreboard</span>
                                </Link>
                                {this.state.isRoleLoaded && this.state.isStudent && (
                                    <Link
                                        to="/student/help-requests"
                                        className="menu__item menu__item--link"
                                        title="My Help Requests"
                                    >
                                        <FaQuestionCircle className="menu__icon" aria-hidden="true" />
                                        <span className="menu__text">Help Requests</span>
                                    </Link>
                                )}

                                {this.state.isRoleLoaded &&
                                    !this.state.isStudent &&
                                    !this.state.isCompetitionAdmin &&
                                    !this.state.isAdminRole && (
                                        <Link
                                            to="/teacher/help-requests"
                                            className="menu__item menu__item--link"
                                            title="My Help Requests"
                                        >
                                            <FaQuestionCircle
                                                className="menu__icon"
                                                aria-hidden="true"
                                            />
                                            <span className="menu__text">Help Requests</span>
                                        </Link>
                                    )}

                                {this.state.isRoleLoaded && this.state.isAdminRole && (
                                    <Link
                                        to="/admin/help-requests"
                                        className="menu__item menu__item--link"
                                        title="View Help Queue"
                                    >
                                        <FaClipboardList className="menu__icon" aria-hidden="true" />
                                        <span className="menu__text">Help Queue</span>
                                    </Link>
                                )}
                                <button
                                    type="button"
                                    className="menu__item menu__item--link"
                                    onClick={this.handleRoleHome}
                                    title="Go to dashboard"
                                >
                                    <FaHome className="menu__icon" aria-hidden="true" />
                                    <span className="menu__text">{this.state.dashboardLabel}</span>
                                </button>
                                <button
                                    type="button"
                                    className="menu__item menu__item--link menu__logout"
                                    onClick={this.handleLogout}
                                    title="Log Out"
                                >
                                    <FaSignOutAlt className="menu__icon" aria-hidden="true" />
                                    <span className="menu__text">Log Out</span>
                                </button>
                            </div>
                        </>
                    )}
                </div>
            </nav>
        );
    }
}

export default MenuComponent;