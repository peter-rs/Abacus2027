import { useEffect, useState } from "react";
import { Helmet } from "react-helmet";
import { FaUsers, FaTshirt } from "react-icons/fa";
import { Link } from "react-router-dom";
import axios from "axios";

import DirectoryBreadcrumbs from '../components/DirectoryBreadcrumbs';
import MenuComponent from '../components/MenuComponent';
import CompetitionStageStatus from '../components/CompetitionStageStatus';

import '../../styling/AdminMenu.scss';
import '../../styling/TeacherHome.scss';

const menuItems = [
    {
        title: 'Team Manage',
        description: 'View your teams, submissions, and scoreboard standing.',
        to: '/teacher/team-manage',
        className: 'admin-menu-nav__item admin-menu-nav__item--team-manage',
        icon: <FaUsers aria-hidden="true" />,
    },
    {
        title: 'School T-Shirts',
        description: 'Tell us how many small, medium, large, and extra-large shirts your school needs.',
        to: '/teacher/tshirts',
        className: 'admin-menu-nav__item admin-menu-nav__item--tshirts',
        icon: <FaTshirt aria-hidden="true" />,
    },
];

export default function TeacherHome() {
    const [tshirtsRegistered, setTshirtsRegistered] = useState(true);

    useEffect(() => {
        const baseUrl = import.meta.env.VITE_API_URL as string | undefined;

        axios
            .get(`${baseUrl}/api/logistics`, {
                headers: { Authorization: `Bearer ${localStorage.getItem('AUTOTA_AUTH_TOKEN')}` },
            })
            .then((res) => {
                const shirts = res.data?.tshirts || {};
                const total =
                    Number(shirts.small || 0) +
                    Number(shirts.medium || 0) +
                    Number(shirts.large || 0) +
                    Number(shirts.xlarge || 0);
                setTshirtsRegistered(total > 0);
            })
            .catch(() => {
                // failing check will save as true.
                setTshirtsRegistered(true);
            });
    }, []);

    return (
        <>
            <Helmet>
                <title>[Teacher] Abacus</title>
            </Helmet>

            <MenuComponent />

            <div className="admin-menu-root">
                <DirectoryBreadcrumbs
                    items={[{ label: 'Teacher Home' }]}
                    trailingSeparator={true}
                />

                <div className="pageTitle">Teacher Home</div>

                <div className="admin-menu-content">
                    <CompetitionStageStatus />

                    {!tshirtsRegistered && (
                        <div className="teacher-home-banner" role="alert">
                            <span className="teacher-home-banner__title">No T-shirts registered yet.</span>
                            <span className="teacher-home-banner__text">
                                Please enter T-shirts needed on the {' '}
                                <Link to="/teacher/tshirts">School T-Shirts</Link> page.
                            </span>
                        </div>
                    )}

                    <div className="admin-menu-intro">
                        <div className="admin-menu-intro__title">Welcome</div>
                        <div className="admin-menu-intro__text">
                            You are signed in as a teacher.
                        </div>
                    </div>

                    <nav
                        className="admin-menu-nav"
                        aria-label="Teacher menu navigation"
                    >
                        {menuItems.map((item) => (
                            <Link
                                key={item.to}
                                to={item.to}
                                className={item.className}
                            >
                                <div className="admin-menu-nav__header">
                                    <div className="admin-menu-nav__icon">
                                        {item.icon}
                                    </div>
                                    <div className="admin-menu-nav__title">
                                        {item.title}
                                    </div>
                                </div>

                                <div className="admin-menu-nav__description">
                                    {item.description}
                                </div>
                            </Link>
                        ))}
                    </nav>
                </div>
            </div>
        </>
    );
}