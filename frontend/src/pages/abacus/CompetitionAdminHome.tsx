import { Helmet } from "react-helmet";

import DirectoryBreadcrumbs from '../components/DirectoryBreadcrumbs';
import MenuComponent from '../components/MenuComponent';
import CompetitionStageStatus from '../components/CompetitionStageStatus';

import '../../styling/AdminMenu.scss';

export default function CompetitionAdminHome() {
    return (
        <>
            <Helmet>
                <title>[Competition Admin] Abacus</title>
            </Helmet>

            <MenuComponent />

            <div className="admin-menu-root">
                <DirectoryBreadcrumbs
                    items={[{ label: 'Competition Admin' }]}
                    trailingSeparator={true}
                />

                <div className="pageTitle">Competition Admin</div>

                <div className="admin-menu-content">
                    <CompetitionStageStatus />

                    <div className="admin-menu-intro">
                        <div className="admin-menu-intro__title">Welcome</div>
                        <div className="admin-menu-intro__text">
                            You are signed in as a competition admin.
                        </div>
                    </div>
                </div>
            </div>
        </>
    );
}
