-- An older version has no way to administer a branch through its grant.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM admin_branches) THEN
        RAISE EXCEPTION 'Cannot remove branch access while additional branches are assigned';
    END IF;
END $$;
DROP TABLE admin_branches;
