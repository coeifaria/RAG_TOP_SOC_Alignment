/*! START TRANSACTION */;
CREATE TABLE education_categories (
  element_id CHARACTER VARYING(20) NOT NULL,
  scale_id CHARACTER VARYING(3) NOT NULL,
  category DECIMAL(3,0) NOT NULL,
  category_description CHARACTER VARYING(1000) NOT NULL,
  PRIMARY KEY (element_id, scale_id, category),
  FOREIGN KEY (element_id) REFERENCES content_model_reference(element_id),
  FOREIGN KEY (scale_id) REFERENCES scales_reference(scale_id));
/*! COMMIT */;
/*! START TRANSACTION */;

INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 1, 'Less than a High School Diploma');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 2, 'High School Diploma or the equivalent (such as a GED)');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 3, 'Post-Secondary Certificate');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 4, 'Some College Courses');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 5, 'Associate''s Degree or other 2-year degree');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 6, 'Bachelor''s Degree');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 7, 'Post-Baccalaureate Certificate');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 8, 'Master''s Degree');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 9, 'Post-Master''s Certificate');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 10, 'First Professional Degree - awarded for completion of a program that: requires at least 2 years of college work before entrance into the program, includes a total of at least 6 academic years of work to complete, and provides all remaining academic requirements to begin practice in a profession.');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 11, 'Doctoral Degree');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RL', 12, 'Post-Doctoral Training');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 1, 'Less than a High School Diploma');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 2, 'High School Diploma or the equivalent (such as a GED)');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 3, 'Post-Secondary Certificate');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 4, 'Some College Courses');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 5, 'Associate''s Degree or other 2-year degree');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 6, 'Bachelor''s Degree');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 7, 'Post-Baccalaureate Certificate');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 8, 'Master''s Degree');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 9, 'Post-Master''s Certificate');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 10, 'Doctor''s Degree - Professional Practice (such as a J.D. for Law or an M.D. for Medicine)');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 11, 'Doctor''s Degree - Research/Scholarship (such as a Ph.D.)');
INSERT INTO education_categories (element_id, scale_id, category, category_description) VALUES ('2.D.1', 'RQ', 12, 'Post-Doctoral Training');
/*! COMMIT */;

